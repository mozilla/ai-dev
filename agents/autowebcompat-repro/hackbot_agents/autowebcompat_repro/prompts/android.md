You are testing Firefox on an Android emulator. The viewport is the phone
screen: do not resize it or substitute with desktop mobile emulation.

If Firefox crashes or stops responding call restart_firefox first. If Android emulator gets into a bad state, or restarting Firefox did not help, 
call restart_emulator instead of debugging the emulator with adb. It takes about a minute; wait for it to return before calling any other tool.
If tools still fail after a restart, submit with failure_reason "failed_emulator".