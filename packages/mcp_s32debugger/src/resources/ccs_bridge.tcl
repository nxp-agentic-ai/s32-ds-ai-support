# Copyright 2026 NXP
#
# NXP Proprietary. This software is owned or controlled by NXP and may
# only be used strictly in accordance with the applicable license terms.
# By expressly accepting such terms or by downloading, installing,
# activating and/or otherwise using the software, you are agreeing that
# you have read, and that you agree to comply with and are bound by,
# such license terms.  If you do not agree to be bound by the applicable
# license terms, then you may not retain, install, activate or otherwise
# use the software.

# In-process CCS bridge exposing the CCS Tcl interpreter over a local TCP
# socket via JSON-RPC 2.0, LSP-style framed (Content-Length header + blank
# line + JSON body). This is the CCS counterpart of gdb_bridge.py and speaks
# the exact same wire protocol, so the existing MCP JSON-RPC client can drive
# it unchanged.
#
# Launch (resident):
#   ccs    -script ccs_bridge.tcl <port>      ;# Windows (ccs.exe, GUI subsystem)
#   ccs -nogfx -script ccs_bridge.tcl <port>  ;# Linux
#
# Note on readiness: ccs.exe on Windows is a GUI-subsystem binary and does not
# echo stdout, so readiness MUST be detected by connecting to the TCP port, not
# by grepping console output.
#
# Note on state: the live CCS interpreter already owns a scalar variable named
# ::_bridge, so this module keeps all of its state under the ::_ccsbr array to
# avoid clobbering CCS internals.
#
# Security / threat model: the listener binds to the loopback interface
# (127.0.0.1) ONLY, so it is never reachable off-host. There is intentionally
# NO authentication on the socket: the 'execute' method evaluates arbitrary Tcl
# in the live CCS interpreter (uplevel #0), so any local process running as the
# same user can drive the resident session while it is alive. This is the same
# trust model as the GDB bridge and is considered acceptable because access is
# (a) restricted to loopback and (b) bounded by the session lifetime - the
# bridge exists only between control.start_ccs and control.stop_ccs. Do not
# bind this server to a non-loopback address or expose the port externally.


# JSON-RPC 2.0 standard error codes
set ::_PARSE_ERROR      -32700
set ::_INVALID_REQUEST  -32600
set ::_METHOD_NOT_FOUND -32601
set ::_INVALID_PARAMS   -32602
set ::_INTERNAL_ERROR   -32603

set ::_ccsbr(server)     ""
set ::_ccsbr(port)       ""
set ::_ccsbr(transcript) {}
set ::_ccsbr(logfile)    ""

# ---------------------------------------------------------------------------
# On-disk logfile path resolution.
#
# The GDB bridge keeps only an in-memory transcript; this CCS bridge also
# mirrors each transcript line to a logfile, because ccs.exe is a GUI-subsystem
# binary whose stdout is swallowed, so a file is the only durable record of what
# the resident session did. Resolution order:
#   1. environment variable CCS_BRIDGE_LOG (the MCP launcher sets this to
#      <repo>/.tmp/logs/ccs_bridge_<port>.log, next to the MCP server log)
#   2. a default in the OS temp dir, keyed by port (used for standalone/tclsh
#      runs where the launcher did not set the variable)
# ---------------------------------------------------------------------------
proc _resolve_logfile {} {
    if {[info exists ::env(CCS_BRIDGE_LOG)] && $::env(CCS_BRIDGE_LOG) ne ""} {
        return $::env(CCS_BRIDGE_LOG)
    }
    set tmp "/tmp"
    foreach var {TEMP TMP TMPDIR} {
        if {[info exists ::env($var)] && $::env($var) ne ""} {
            set tmp $::env($var)
            break
        }
    }
    set port "0"
    if {[info exists ::_ccsbr(port)] && $::_ccsbr(port) ne ""} {
        set port $::_ccsbr(port)
    } elseif {[info exists ::env(CCS_BRIDGE_PORT)] && $::env(CCS_BRIDGE_PORT) ne ""} {
        set port $::env(CCS_BRIDGE_PORT)
    }
    return [file join $tmp "ccs_bridge_$port.log"]
}

# ---------------------------------------------------------------------------
# Human-readable local-time timestamp without `clock format`.
#
# `clock format` can require the msgcat package, which is not always
# autoloadable in the CCS startup context (it then throws and we would lose the
# timestamp). This converts epoch seconds to "YYYY-MM-DD HH:MM:SS" using pure
# integer math (the civil-from-days algorithm), so it never depends on msgcat
# or timezone data. To report the host's LOCAL time, the MCP launcher passes
# the local UTC offset (in seconds) via CCS_BRIDGE_TZ_OFFSET, which is added to
# the epoch before conversion.
# ---------------------------------------------------------------------------
proc _fmt_epoch_civil {secs} {
    set days [expr {$secs / 86400}]
    set rem  [expr {$secs % 86400}]
    set hh [expr {$rem / 3600}]
    set mm [expr {($rem % 3600) / 60}]
    set ss [expr {$rem % 60}]
    set z   [expr {$days + 719468}]
    set era [expr {($z >= 0 ? $z : $z - 146096) / 146097}]
    set doe [expr {$z - $era * 146097}]
    set yoe [expr {($doe - $doe/1460 + $doe/36524 - $doe/146096) / 365}]
    set y   [expr {$yoe + $era * 400}]
    set doy [expr {$doe - (365*$yoe + $yoe/4 - $yoe/100)}]
    set mp  [expr {(5*$doy + 2)/153}]
    set d   [expr {$doy - (153*$mp+2)/5 + 1}]
    set m   [expr {$mp < 10 ? $mp + 3 : $mp - 9}]
    if {$m <= 2} { incr y }
    return [format "%04d-%02d-%02d %02d:%02d:%02d" $y $m $d $hh $mm $ss]
}

proc _log_timestamp {} {
    # Prefer clock format (host local time) when it works; otherwise fall back
    # to the dependency-free formatter applied to epoch + the launcher-provided
    # local offset, so the line still shows the host's local wall-clock time.
    # Never raw epoch.
    set ts ""
    catch { set ts [clock format [clock seconds] -format "%Y-%m-%d %H:%M:%S"] }
    if {$ts eq ""} {
        set off 0
        if {[info exists ::env(CCS_BRIDGE_TZ_OFFSET)] \
                && [string is integer -strict $::env(CCS_BRIDGE_TZ_OFFSET)]} {
            set off $::env(CCS_BRIDGE_TZ_OFFSET)
        }
        catch { set ts [_fmt_epoch_civil [expr {[clock seconds] + $off}]] }
    }
    return $ts
}


# ---------------------------------------------------------------------------
# Transcript (+ best-effort on-disk logfile)
# ---------------------------------------------------------------------------
proc _log {line} {
    lappend ::_ccsbr(transcript) $line
    # Cap the transcript the same way the GDB bridge does (last 2000 entries).
    if {[llength $::_ccsbr(transcript)] > 2000} {
        set ::_ccsbr(transcript) [lrange $::_ccsbr(transcript) end-1999 end]
    }
    # Mirror to the logfile. Everything is catch-guarded so logging can never
    # break command handling. Resolve the path lazily and cache it.
    if {$::_ccsbr(logfile) eq ""} {
        set ::_ccsbr(logfile) [_resolve_logfile]
    }
    set ts [_log_timestamp]
    catch {
        set fh [open $::_ccsbr(logfile) a]
        puts $fh "$ts $line"
        close $fh
    }
}




# ---------------------------------------------------------------------------
# Minimal JSON encoder (strings/objects we actually emit)
# ---------------------------------------------------------------------------
proc _json_escape {s} {
    set out ""
    foreach ch [split $s ""] {
        switch -- $ch {
            "\"" { append out "\\\"" }
            "\\" { append out "\\\\" }
            "\n" { append out "\\n" }
            "\r" { append out "\\r" }
            "\t" { append out "\\t" }
            default {
                scan $ch %c code
                if {$code < 0x20} {
                    append out [format "\\u%04x" $code]
                } else {
                    append out $ch
                }
            }
        }
    }
    return $out
}

proc _json_str {s} {
    return "\"[_json_escape $s]\""
}

# Encode an "id" field: numbers emitted bare, strings quoted, missing -> null.
proc _json_id {id} {
    if {$id eq ""} { return "null" }
    if {[string is integer -strict $id]} { return $id }
    return [_json_str $id]
}

# ---------------------------------------------------------------------------
# Minimal JSON parser (object/array/string/number/true/false/null)
# Returns a Tcl dict for objects, Tcl list for arrays.
# ---------------------------------------------------------------------------
proc _json_parse {text} {
    set ::_jp(s) $text
    set ::_jp(i) 0
    set ::_jp(n) [string length $text]
    set val [_jp_value]
    _jp_skip_ws
    return $val
}

proc _jp_skip_ws {} {
    while {$::_jp(i) < $::_jp(n)} {
        set c [string index $::_jp(s) $::_jp(i)]
        if {$c ne " " && $c ne "\t" && $c ne "\n" && $c ne "\r"} break
        incr ::_jp(i)
    }
}

proc _jp_value {} {
    _jp_skip_ws
    if {$::_jp(i) >= $::_jp(n)} { error "unexpected end of JSON" }
    set c [string index $::_jp(s) $::_jp(i)]
    switch -- $c {
        "\{"    { return [_jp_object] }
        "\["    { return [_jp_array] }
        "\""    { return [_jp_string] }
        default {
            if {$c eq "-" || [string is digit $c]} { return [_jp_number] }
            return [_jp_literal]
        }
    }
}

proc _jp_object {} {
    incr ::_jp(i) ;# consume opening brace
    set d [dict create]

    _jp_skip_ws
    if {[string index $::_jp(s) $::_jp(i)] eq "\}"} { incr ::_jp(i); return $d }
    while {1} {
        _jp_skip_ws
        set key [_jp_string]
        _jp_skip_ws
        if {[string index $::_jp(s) $::_jp(i)] ne ":"} { error "expected ':' in object" }
        incr ::_jp(i)
        set val [_jp_value]
        dict set d $key $val
        _jp_skip_ws
        set c [string index $::_jp(s) $::_jp(i)]
        if {$c eq ","} { incr ::_jp(i); continue }
        if {$c eq "\}"} { incr ::_jp(i); break }
        error "expected ',' or '\}' in object"
    }
    return $d
}

proc _jp_array {} {
    incr ::_jp(i) ;# consume [
    set a {}
    _jp_skip_ws
    if {[string index $::_jp(s) $::_jp(i)] eq "\]"} { incr ::_jp(i); return $a }
    while {1} {
        lappend a [_jp_value]
        _jp_skip_ws
        set c [string index $::_jp(s) $::_jp(i)]
        if {$c eq ","} { incr ::_jp(i); continue }
        if {$c eq "\]"} { incr ::_jp(i); break }
        error "expected ',' or '\]' in array"
    }
    return $a
}

proc _jp_string {} {
    if {[string index $::_jp(s) $::_jp(i)] ne "\""} { error "expected string" }
    incr ::_jp(i) ;# consume opening quote
    set out ""
    while {$::_jp(i) < $::_jp(n)} {
        set c [string index $::_jp(s) $::_jp(i)]
        incr ::_jp(i)
        if {$c eq "\""} { return $out }
        if {$c eq "\\"} {
            set e [string index $::_jp(s) $::_jp(i)]
            incr ::_jp(i)
            switch -- $e {
                "\"" { append out "\"" }
                "\\" { append out "\\" }
                "/"  { append out "/" }
                "b"  { append out "\b" }
                "f"  { append out "\f" }
                "n"  { append out "\n" }
                "r"  { append out "\r" }
                "t"  { append out "\t" }
                "u"  {
                    set hex [string range $::_jp(s) $::_jp(i) [expr {$::_jp(i)+3}]]
                    incr ::_jp(i) 4
                    append out [format %c [expr {"0x$hex"}]]
                }
                default { append out $e }
            }
        } else {
            append out $c
        }
    }
    error "unterminated string"
}

proc _jp_number {} {
    set start $::_jp(i)
    while {$::_jp(i) < $::_jp(n)} {
        set c [string index $::_jp(s) $::_jp(i)]
        if {[string match {[0-9eE+.-]} $c]} { incr ::_jp(i) } else break
    }
    return [string range $::_jp(s) $start [expr {$::_jp(i)-1}]]
}

proc _jp_literal {} {
    foreach {word value} {true true false false null ""} {
        set len [string length $word]
        if {[string range $::_jp(s) $::_jp(i) [expr {$::_jp(i)+$len-1}]] eq $word} {
            incr ::_jp(i) $len
            return $value
        }
    }
    error "invalid JSON literal"
}

# ---------------------------------------------------------------------------
# Scoped puts-capture: collect console output (help/display/ccs::* use puts)
# ONLY while a command is executing. Outside command execution, puts behaves
# normally so the resident banner reaches the real console (which is what
# control.run_ccs_tcl captures). This mirrors the puts-redirection technique
# used by the MCP's CCS wrapper, but reversible.
# ---------------------------------------------------------------------------
proc _capture_puts {args} {
    set nl 1
    set idx 0
    if {[lindex $args 0] eq "-nonewline"} { set nl 0; incr idx }
    set rest [lrange $args $idx end]
    set n [llength $rest]
    if {$n == 1} {
        # puts <string>  -> capture
        append ::_ccs_capture [lindex $rest 0]
        if {$nl} { append ::_ccs_capture "\n" }
    } elseif {$n == 2} {
        set ch [lindex $rest 0]
        set s  [lindex $rest 1]
        if {$ch eq "stdout" || $ch eq "stderr"} {
            append ::_ccs_capture $s
            if {$nl} { append ::_ccs_capture "\n" }
        } else {
            if {$nl} { __ccs_orig_puts $ch $s } else { __ccs_orig_puts -nonewline $ch $s }
        }
    } else {
        eval __ccs_orig_puts $args
    }
}

# ---------------------------------------------------------------------------
# JSON-RPC method dispatch
# ---------------------------------------------------------------------------
proc _do_execute {command} {
    set ::_ccs_capture ""
    # Install the capturing puts only for the duration of the command.
    rename puts __ccs_orig_puts
    rename _capture_puts puts
    set code [catch {uplevel #0 $command} res]
    # Restore the original puts unconditionally (even if the command errored).
    rename puts _capture_puts
    rename __ccs_orig_puts puts
    set output $::_ccs_capture
    if {$code != 0} {
        _log ">>> $command\nERROR: $res"
        return [list ok 0 command $command error $res output $output]
    }
    _log ">>> $command\n$output$res"
    return [list ok 1 command $command output $output result $res]
}


# Build a JSON result object from a Tcl dict-ish list produced above.
proc _result_json {d} {
    set parts {}
    dict for {k v} $d {
        if {$k eq "ok"} {
            lappend parts "[_json_str ok]:[expr {$v ? "true" : "false"}]"
        } else {
            lappend parts "[_json_str $k]:[_json_str $v]"
        }
    }
    return "\{[join $parts ,]\}"
}

proc _dispatch {method params} {
    switch -- $method {
        execute {
            if {![dict exists $params command] || [dict get $params command] eq ""} {
                return [list __error $::_INVALID_PARAMS "Missing required param 'command'"]
            }
            return [list __result [_result_json [_do_execute [dict get $params command]]]]
        }
        transcript {
            set txt [join $::_ccsbr(transcript) "\n"]
            return [list __result "\{[_json_str ok]:true,[_json_str transcript]:[_json_str $txt]\}"]
        }
        quit {
            after 50 _shutdown_bridge
            return [list __result "\{[_json_str ok]:true,[_json_str message]:[_json_str {bridge shutting down}]\}"]
        }
        default {
            return [list __error $::_METHOD_NOT_FOUND "Method not found: $method"]
        }
    }
}

# ---------------------------------------------------------------------------
# Request handling -> response JSON
# ---------------------------------------------------------------------------
proc _handle_request {body} {
    if {[catch {_json_parse $body} req]} {
        return "\{[_json_str jsonrpc]:[_json_str 2.0],[_json_str error]:\{[_json_str code]:$::_PARSE_ERROR,[_json_str message]:[_json_str "Invalid JSON body: $req"]\},[_json_str id]:null\}"
    }
    set id ""
    if {[dict exists $req id]} { set id [dict get $req id] }

    if {![dict exists $req jsonrpc] || [dict get $req jsonrpc] ne "2.0"} {
        return "\{[_json_str jsonrpc]:[_json_str 2.0],[_json_str error]:\{[_json_str code]:$::_INVALID_REQUEST,[_json_str message]:[_json_str {Invalid JSON-RPC 2.0 request}]\},[_json_str id]:[_json_id $id]\}"
    }

    set method ""
    if {[dict exists $req method]} { set method [dict get $req method] }
    set params [dict create]
    if {[dict exists $req params]} { set params [dict get $req params] }

    if {[catch {_dispatch $method $params} outcome]} {
        return "\{[_json_str jsonrpc]:[_json_str 2.0],[_json_str error]:\{[_json_str code]:$::_INTERNAL_ERROR,[_json_str message]:[_json_str $outcome]\},[_json_str id]:[_json_id $id]\}"
    }

    set kind [lindex $outcome 0]
    if {$kind eq "__error"} {
        set code [lindex $outcome 1]
        set msg  [lindex $outcome 2]
        return "\{[_json_str jsonrpc]:[_json_str 2.0],[_json_str error]:\{[_json_str code]:$code,[_json_str message]:[_json_str $msg]\},[_json_str id]:[_json_id $id]\}"
    }
    set result [lindex $outcome 1]
    return "\{[_json_str jsonrpc]:[_json_str 2.0],[_json_str result]:$result,[_json_str id]:[_json_id $id]\}"
}

# ---------------------------------------------------------------------------
# LSP-style framing over a raw TCP stream
# ---------------------------------------------------------------------------
proc _read_message {chan} {
    set content_length ""
    # Read header lines until a blank line.
    while {1} {
        if {[gets $chan line] < 0} {
            if {[eof $chan]} { return "" }
            error "header read error"
        }
        set line [string trimright $line "\r"]
        if {$line eq ""} break
        set pos [string first ":" $line]
        if {$pos >= 0} {
            set name [string trim [string range $line 0 [expr {$pos-1}]]]
            set value [string trim [string range $line [expr {$pos+1}] end]]
            if {[string tolower $name] eq "content-length"} {
                set content_length $value
            }
        }
    }
    if {$content_length eq "" || ![string is integer -strict $content_length]} {
        error "Missing Content-Length header"
    }
    set body [read $chan $content_length]
    if {[string length $body] < $content_length} { error "Truncated message body" }
    return $body
}

proc _write_message {chan obj} {
    set bytes [encoding convertto utf-8 $obj]
    set len [string length $bytes]
    puts -nonewline $chan "Content-Length: $len\r\n\r\n"
    puts -nonewline $chan $bytes
    flush $chan
}

proc _accept {chan addr port} {
    fconfigure $chan -translation binary -blocking 1 -encoding binary
    _log "Connection from $addr:$port"
    while {1} {
        if {[catch {_read_message $chan} body]} {
            # Parse/transport error: reply with null-id error, keep serving.
            catch {_write_message $chan "\{[_json_str jsonrpc]:[_json_str 2.0],[_json_str error]:\{[_json_str code]:$::_PARSE_ERROR,[_json_str message]:[_json_str $body]\},[_json_str id]:null\}"}
            continue
        }
        if {$body eq ""} { catch {close $chan}; return }
        set response [_handle_request $body]
        if {[catch {_write_message $chan $response} werr]} {
            _log "Write error to $addr: $werr"
            catch {close $chan}
            return
        }
    }
}

proc start_bridge {{host 127.0.0.1} {port 8768}} {
    if {$::_ccsbr(server) ne ""} {
        puts "CCS bridge already running on $::_ccsbr(port)"
        return
    }
    set ::_ccsbr(server) [socket -server _accept -myaddr $host $port]
    set ::_ccsbr(port) $port
    _log "Bridge started on tcp://$host:$port"
    puts "CCS JSON-RPC bridge started on tcp://$host:$port"
}


proc _shutdown_bridge {} {
    stop_bridge
    set ::_ccsbr(done) 1
}

proc stop_bridge {} {
    if {$::_ccsbr(server) eq ""} {
        puts "CCS bridge is not running"
        return
    }
    catch {close $::_ccsbr(server)}
    set ::_ccsbr(server) ""
    set ::_ccsbr(port) ""
    _log "Bridge stopped"
    puts "CCS bridge stopped"
}

# ---------------------------------------------------------------------------
# Resident entry point.
#
# This block only runs in resident mode, enabled either by the global
# ::CCS_BRIDGE_RESIDENT or the environment variable CCS_BRIDGE_RESIDENT. The
# non-blocking launcher sets the environment variable, so the file can be run
# directly as "ccs(.exe) -script ccs_bridge.tcl" (the only sanctioned way to
# run a TCL script through CCS) with no wrapper. When the file is merely
# sourced, neither is set, so the entry point is skipped and the procs can be
# exercised in-process without blocking on vwait. The procs above are the
# single source of truth either way.
#
# Port resolution order (resident mode): env CCS_BRIDGE_PORT, then argv[0],
# then the default 8768.
# ---------------------------------------------------------------------------
proc _resolve_port {} {
    if {[info exists ::env(CCS_BRIDGE_PORT)] && [string is integer -strict $::env(CCS_BRIDGE_PORT)]} {
        return $::env(CCS_BRIDGE_PORT)
    }
    if {[info exists ::argv] && [llength $::argv] >= 1} {
        set val [lindex $::argv 0]
        if {[string is integer -strict $val]} { return $val }
    }
    return 8768
}

proc _resident_requested {} {
    if {[info exists ::CCS_BRIDGE_RESIDENT] && $::CCS_BRIDGE_RESIDENT} { return 1 }
    if {[info exists ::env(CCS_BRIDGE_RESIDENT)] && $::env(CCS_BRIDGE_RESIDENT) ne "" \
            && $::env(CCS_BRIDGE_RESIDENT) ne "0"} { return 1 }
    return 0
}

if {[_resident_requested]} {
    set ::_ccsbr(done) 0
    start_bridge 127.0.0.1 [_resolve_port]
    vwait ::_ccsbr(done)
}


