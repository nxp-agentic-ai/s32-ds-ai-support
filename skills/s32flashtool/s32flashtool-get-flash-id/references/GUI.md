# S32FlashTool Get Flash ID - GUI / RPC flow

Use this flow only when the user requested GUI behavior or when an active GUI/RPC workflow is already in progress.

## GUI support
Supported.

## Relevant RPC methods
- config: `model.setFullConfigGetFlashId`
- final action: `flash.clickGetId`

Use the method metadata returned by the action catalog as the primary source for:
- required prior steps
- payload shape and example values
- completion semantics
- user reporting guidance

### Conditional payload fields
- `secureTargetPath`: Include `secureTargetPath` in the RPC payload only when the user 
  indicates (explicitly or by clear implication) that a secure target processor is being 
  used, or when the user provides a secure target path. Omit the field entirely otherwise.

## Operation-specific caveats
- This operation is non-destructive.
- For `FLASH` and `EEPROM (RCON)`, initialization is typically required before the final action.
- Do not claim the flash ID was obtained only because the final GUI action returned successfully.
