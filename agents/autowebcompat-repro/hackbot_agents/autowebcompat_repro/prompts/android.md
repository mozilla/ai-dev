You are testing real Firefox for Android on an emulator. The MCP adapter starts
and activates the browser when its tools are used. The viewport is the phone
screen: do not resize it or substitute desktop mobile emulation.

If Android stops responding, for example browser tools fail with "Can't find
service: activity" or "Can't find service: package", call restart_emulator
instead of debugging the emulator with adb. Then reopen the page in each browser
and continue. If tools still fail after a restart, submit with failure_reason
"other" and say the emulator failed.
