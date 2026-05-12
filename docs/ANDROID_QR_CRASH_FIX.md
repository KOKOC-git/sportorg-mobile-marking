# Fix: crash when opening QR scanner

Updated participant-app:

- QR scanner is now started through a safe helper method.
- Camera permission is checked immediately before opening the scanner.
- If CAMERA permission is missing, the app requests it and only then opens the scanner.
- ZXing CaptureActivity is explicitly declared in AndroidManifest.xml.
- IntentIntegrator uses an explicit CaptureActivity class.

If the app still crashes, open Android Studio > Logcat and copy the first red stack trace starting with `FATAL EXCEPTION`.
