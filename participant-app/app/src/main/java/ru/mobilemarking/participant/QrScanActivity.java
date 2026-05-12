package ru.mobilemarking.participant;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.os.Bundle;
import android.graphics.Color;
import android.view.Gravity;
import android.view.ViewGroup;
import android.widget.LinearLayout;
import android.widget.TextView;
import android.widget.Toast;

import com.google.zxing.BarcodeFormat;
import com.google.zxing.ResultPoint;
import com.journeyapps.barcodescanner.BarcodeCallback;
import com.journeyapps.barcodescanner.BarcodeResult;
import com.journeyapps.barcodescanner.DecoratedBarcodeView;
import com.journeyapps.barcodescanner.DefaultDecoderFactory;

import java.util.Collections;
import java.util.List;

public class QrScanActivity extends Activity {
    private DecoratedBarcodeView barcodeView;
    private boolean returned = false;
    private String mode = "";

    @Override protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        mode = getIntent().getStringExtra("mode");
        if (mode == null) mode = "";
        String prompt = getIntent().getStringExtra("prompt");
        if (prompt == null || prompt.trim().isEmpty()) prompt = "Наведите камеру на QR-код";

        if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
            finishWithError("Нет разрешения камеры");
            return;
        }

        try {
            LinearLayout root = new LinearLayout(this);
            root.setOrientation(LinearLayout.VERTICAL);
            root.setPadding(dp(16), systemBarHeight("status_bar_height") + dp(16), dp(16), systemBarHeight("navigation_bar_height") + dp(16));
            root.setBackgroundColor(Color.WHITE);

            TextView title = new TextView(this);
            title.setText(prompt);
            title.setTextSize(18);
            title.setGravity(Gravity.CENTER_HORIZONTAL);
            title.setPadding(0, 0, 0, 12);
            root.addView(title, new LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT,
                    ViewGroup.LayoutParams.WRAP_CONTENT));

            barcodeView = new DecoratedBarcodeView(this);
            barcodeView.getBarcodeView().setDecoderFactory(
                    new DefaultDecoderFactory(Collections.singletonList(BarcodeFormat.QR_CODE)));
            root.addView(barcodeView, new LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT,
                    0,
                    1f));

            TextView hint = new TextView(this);
            hint.setText("Если сканер не работает — нажмите Назад и используйте ручной ввод QR.");
            hint.setTextSize(14);
            hint.setPadding(0, 12, 0, 0);
            root.addView(hint, new LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT,
                    ViewGroup.LayoutParams.WRAP_CONTENT));

            setContentView(root);
            barcodeView.decodeContinuous(callback);
        } catch (Exception e) {
            finishWithError("Ошибка запуска QR-сканера: " + e.getMessage());
        }
    }

    private int dp(int value) { return Math.round(value * getResources().getDisplayMetrics().density); }
    private int systemBarHeight(String name) {
        int id = getResources().getIdentifier(name, "dimen", "android");
        return id > 0 ? getResources().getDimensionPixelSize(id) : 0;
    }

    private final BarcodeCallback callback = new BarcodeCallback() {
        @Override public void barcodeResult(BarcodeResult result) {
            if (returned || result == null || result.getText() == null || result.getText().trim().isEmpty()) return;
            returned = true;
            try {
                if (barcodeView != null) barcodeView.pause();
            } catch (Exception ignored) {}
            Intent data = new Intent();
            data.putExtra("qr_contents", result.getText());
            data.putExtra("mode", mode);
            setResult(RESULT_OK, data);
            finish();
        }
        @Override public void possibleResultPoints(List<ResultPoint> resultPoints) {}
    };

    @Override protected void onResume() {
        super.onResume();
        try {
            if (barcodeView != null) barcodeView.resume();
        } catch (Exception e) {
            Toast.makeText(this, "Камера не открылась: " + e.getMessage(), Toast.LENGTH_LONG).show();
            finishWithError("Камера не открылась: " + e.getMessage());
        }
    }

    @Override protected void onPause() {
        try {
            if (barcodeView != null) barcodeView.pause();
        } catch (Exception ignored) {}
        super.onPause();
    }

    private void finishWithError(String message) {
        Intent data = new Intent();
        data.putExtra("error", message == null ? "Ошибка QR-сканера" : message);
        data.putExtra("mode", mode);
        setResult(RESULT_FIRST_USER, data);
        finish();
    }
}
