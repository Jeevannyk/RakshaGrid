@echo off
rem Links the laptop and the gateway phone over USB (no Wi-Fi, no internet). Re-run after replugging the cable.
rem   laptop 127.0.0.1:18080 -> phone :8080   the hub calls the gateway app's Local Server
rem   phone  127.0.0.1:9876  -> laptop :8000  the gateway app calls the hub's /webhook/gateway
adb start-server
adb devices
adb forward tcp:18080 tcp:8080
adb reverse tcp:9876 tcp:8000
echo.
adb forward --list
adb reverse --list
echo.
echo If no device is listed, or it says "unauthorized": unlock the phone, accept the USB debugging prompt, run this again.
pause
