# QR scanner safe mode

Participant app no longer launches the default ZXing CaptureActivity through IntentIntegrator.
It uses an internal QrScanActivity and has a manual QR input fallback.

If camera scanning crashes or does not open on a specific phone:

1. Use **Ввести QR соревнования вручную**.
2. Copy/paste the QR payload from the secretary panel.
3. Send Logcat starting from `FATAL EXCEPTION` for exact diagnosis.

The participant app must be rebuilt and the old APK must be uninstalled before testing.
