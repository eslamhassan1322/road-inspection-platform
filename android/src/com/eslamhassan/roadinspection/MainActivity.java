package com.eslamhassan.roadinspection;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.MediaStore;
import android.view.View;
import android.widget.EditText;
import android.widget.ImageView;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class MainActivity extends Activity {

    private static final int REQ_PICK = 2001;
    private static final int REQ_CAPTURE = 2002;
    private static final int REQ_PERMISSIONS = 2004;
    private static final int MAX_SIDE = 1600;

    private static final String MODEL_ASSET = "road_damage.tflite";
    private static final String LABELS_ASSET = "labels.txt";
    private static final String INFO_ASSET = "model_info.txt";

    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private final Handler main = new Handler(Looper.getMainLooper());

    private ImageView imageView;
    private TextView status;
    private TextView results;
    private ProgressBar progress;
    private TextView severityView;
    private EditText districtView;
    private Db db;

    private Detector detector;
    private ModelInfo modelInfo;
    private File pendingCapture;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);

        imageView = (ImageView) findViewById(R.id.image);
        status = (TextView) findViewById(R.id.status);
        results = (TextView) findViewById(R.id.results);
        progress = (ProgressBar) findViewById(R.id.progress);
        severityView = (TextView) findViewById(R.id.severity);
        districtView = (EditText) findViewById(R.id.district);
        TextView modelInfoView = (TextView) findViewById(R.id.modelInfo);
        TextView warningView = (TextView) findViewById(R.id.modelWarning);

        db = new Db(this);
        modelInfo = ModelInfo.load(this, INFO_ASSET);
        modelInfoView.setText(modelInfo.banner());
        if (modelInfo.placeholder) {
            warningView.setVisibility(View.VISIBLE);
            warningView.setText("Placeholder model. This build ships a stock YOLO checkpoint so the on-device "
                    + "pipeline can be tested end to end. It does not know the road-damage classes. "
                    + "The trained RDD2022 model replaces it in the next build.");
        }

        findViewById(R.id.btnPick).setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                Intent intent = new Intent(Intent.ACTION_GET_CONTENT);
                intent.setType("image/*");
                intent.addCategory(Intent.CATEGORY_OPENABLE);
                startActivityForResult(Intent.createChooser(intent, "Choose a road photo"), REQ_PICK);
            }
        });

        findViewById(R.id.btnCamera).setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                String[] wanted = new String[]{Manifest.permission.CAMERA, Manifest.permission.ACCESS_FINE_LOCATION};
                boolean missing = false;
                for (String permission : wanted) {
                    if (checkSelfPermission(permission) != PackageManager.PERMISSION_GRANTED) missing = true;
                }
                if (missing) {
                    requestPermissions(wanted, REQ_PERMISSIONS);
                } else {
                    launchCamera();
                }
            }
        });

        findViewById(R.id.btnHistory).setOnClickListener(new View.OnClickListener() {
            @Override
            public void onClick(View v) {
                startActivity(new Intent(MainActivity.this, HistoryActivity.class));
            }
        });

        loadDetectorAsync();
    }

    private void loadDetectorAsync() {
        status.setText("Loading the model...");
        worker.execute(new Runnable() {
            @Override
            public void run() {
                try {
                    detector = new Detector(MainActivity.this, MODEL_ASSET, LABELS_ASSET);
                    final String msg = "Model ready: " + detector.getNumClasses() + " classes, runs on the phone.";
                    main.post(new Runnable() {
                        @Override
                        public void run() {
                            status.setText(msg);
                        }
                    });
                } catch (final IOException e) {
                    main.post(new Runnable() {
                        @Override
                        public void run() {
                            status.setText("Could not load the model: " + e.getMessage());
                        }
                    });
                }
            }
        });
    }

    private void launchCamera() {
        try {
            File dir = new File(getCacheDir(), "captures");
            if (!dir.exists() && !dir.mkdirs()) throw new IOException("no cache dir");
            pendingCapture = new File(dir, "capture_" + System.currentTimeMillis() + ".jpg");
            Uri output = LocalFileProvider.uriFor(pendingCapture);
            Intent intent = new Intent(MediaStore.ACTION_IMAGE_CAPTURE);
            intent.putExtra(MediaStore.EXTRA_OUTPUT, output);
            intent.addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION);
            startActivityForResult(intent, REQ_CAPTURE);
        } catch (IOException e) {
            Toast.makeText(this, "Could not open the camera: " + e.getMessage(), Toast.LENGTH_LONG).show();
        }
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] results) {
        if (requestCode == REQ_PERMISSIONS) {
            boolean cameraOk = checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED;
            if (cameraOk) {
                if (checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) != PackageManager.PERMISSION_GRANTED) {
                    status.setText("Camera ready. Location is off, so photos taken here will have no position - that is fine, it is left empty rather than guessed.");
                }
                launchCamera();
            } else {
                status.setText("Camera permission was refused. You can still choose a photo from the gallery.");
            }
            return;
        }
        super.onRequestPermissionsResult(requestCode, permissions, results);
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        if (resultCode != RESULT_OK) {
            if (requestCode == REQ_CAPTURE) pendingCapture = null;
            super.onActivityResult(requestCode, resultCode, data);
            return;
        }
        if (requestCode == REQ_PICK && data != null && data.getData() != null) {
            runOnImage(data.getData(), false);
            return;
        }
        if (requestCode == REQ_CAPTURE && pendingCapture != null) {
            runOnImage(Uri.fromFile(pendingCapture), true);
            return;
        }
        super.onActivityResult(requestCode, resultCode, data);
    }

    private void runOnImage(final Uri uri, final boolean captured) {
        final String district = districtView.getText().toString();
        progress.setVisibility(View.VISIBLE);
        status.setText("Running the model on the phone...");
        results.setText("");
        worker.execute(new Runnable() {
            @Override
            public void run() {
                Bitmap bitmap = null;
                try {
                    bitmap = decode(uri);
                } catch (IOException e) {
                    showError("Could not read that image: " + e.getMessage());
                    return;
                }
                if (bitmap == null) {
                    showError("Could not read that image.");
                    return;
                }
                final Detector local = detector;
                if (local == null) {
                    showError("The model is still loading. Try again in a moment.");
                    return;
                }
                // Position: the photo's own EXIF first; for a photo just taken here, the
                // phone's fix as a fallback. Anything missing stays null - never guessed.
                Gps.Fix fix = Gps.fromPhotoExif(MainActivity.this, uri);
                if (fix == null && captured) {
                    fix = Gps.deviceFix(MainActivity.this, 8000);
                }
                final Gps.Fix position = fix;
                final Detector.Result result = local.detect(bitmap);
                final Severity.Assessment assessment = Severity.assess(result.detections, result.imageWidth, result.imageHeight);
                final String savedPath = saveCopy(bitmap, result);
                final String summary = summarise(result);
                final String json = toJson(result);
                final String stamp = new SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.US).format(new Date());
                StringBuilder reasonText = new StringBuilder();
                for (String reason : assessment.reasons) {
                    if (reasonText.length() > 0) reasonText.append(" ");
                    reasonText.append(reason);
                }
                String sourceName = savedPath == null ? "photo" : new java.io.File(savedPath).getName();
                db.save(stamp, sourceName, modelInfo.banner(), Detector.INPUT_SIZE,
                        Detector.CONF_THRESHOLD, Detector.IOU_THRESHOLD,
                        result.imageWidth, result.imageHeight,
                        result.detections.size(), assessment.level, assessment.score,
                        reasonText.toString(), assessment.recommendation(),
                        position == null ? null : position.latitude,
                        position == null ? null : position.longitude,
                        position == null ? null : position.source,
                        district,
                        modelInfo.modelVersion, modelInfo.datasetVersion, modelInfo.checkpointId,
                        json);

                main.post(new Runnable() {
                    @Override
                    public void run() {
                        progress.setVisibility(View.GONE);
                        imageView.setImageBitmap(result.annotated);
                        status.setText(result.detections.size() + " detection(s) in " + result.inferenceMs + " ms. Saved locally.");
                        severityView.setVisibility(View.VISIBLE);
                        severityView.setText("Severity: " + assessment.level
                                + "   (" + String.format(Locale.US, "%.1f", assessment.score) + "/100)");
                        StringBuilder sb = new StringBuilder();
                        for (String reason : assessment.reasons) {
                            sb.append("- ").append(reason).append("\n");
                        }
                        sb.append("\n");
                        for (Detector.Detection d : result.detections) {
                            sb.append(d.label)
                              .append("  ")
                              .append(Math.round(d.confidence * 100))
                              .append("%\n");
                        }
                        if (result.detections.isEmpty()) {
                            sb.append("Nothing above the confidence threshold.");
                        }
                        if (position == null) {
                            sb.append("\nLocation: none recorded (no GPS in the photo and no fix available).\n");
                        } else {
                            sb.append(String.format(Locale.US, "\nLocation: %.5f, %.5f (%s)\n",
                                    position.latitude, position.longitude, position.source));
                        }
                        sb.append("\n").append(assessment.recommendation());
                        results.setText(sb.toString());
                    }
                });
            }
        });
    }

    private String summarise(Detector.Result result) {
        if (result.detections.isEmpty()) return "no detections";
        StringBuilder sb = new StringBuilder();
        for (int i = 0; i < result.detections.size(); i++) {
            if (i > 0) sb.append(", ");
            Detector.Detection d = result.detections.get(i);
            sb.append(d.label).append(" ").append(Math.round(d.confidence * 100)).append("%");
            if (i >= 3) {
                sb.append(", ...");
                break;
            }
        }
        return sb.toString();
    }

    private String toJson(Detector.Result result) {
        StringBuilder sb = new StringBuilder("[");
        for (int i = 0; i < result.detections.size(); i++) {
            Detector.Detection d = result.detections.get(i);
            if (i > 0) sb.append(",");
            sb.append("{\"label\":\"").append(d.label.replace("\"", ""))
              .append("\",\"confidence\":").append(String.format(Locale.US, "%.4f", d.confidence))
              .append(",\"x1\":").append(Math.round(d.box.left))
              .append(",\"y1\":").append(Math.round(d.box.top))
              .append(",\"x2\":").append(Math.round(d.box.right))
              .append(",\"y2\":").append(Math.round(d.box.bottom))
              .append("}");
        }
        return sb.append("]").toString();
    }

    private String saveCopy(Bitmap bitmap, Detector.Result result) {
        try {
            File dir = new File(getFilesDir(), "inspections");
            if (!dir.exists() && !dir.mkdirs()) return null;
            File out = new File(dir, "inspection_" + System.currentTimeMillis() + ".jpg");
            OutputStream os = new FileOutputStream(out);
            try {
                result.annotated.compress(Bitmap.CompressFormat.JPEG, 85, os);
            } finally {
                os.close();
            }
            return out.getAbsolutePath();
        } catch (IOException e) {
            return null;
        }
    }

    private Bitmap decode(Uri uri) throws IOException {
        InputStream in = getContentResolver().openInputStream(uri);
        if (in == null) return null;
        try {
            BitmapFactory.Options bounds = new BitmapFactory.Options();
            bounds.inJustDecodeBounds = true;
            BitmapFactory.decodeStream(in, null, bounds);
            in.close();

            in = getContentResolver().openInputStream(uri);
            BitmapFactory.Options opts = new BitmapFactory.Options();
            int sample = 1;
            int largest = Math.max(bounds.outWidth, bounds.outHeight);
            while (largest / sample > MAX_SIDE) sample *= 2;
            opts.inSampleSize = sample;
            opts.inPreferredConfig = Bitmap.Config.ARGB_8888;
            return BitmapFactory.decodeStream(in, null, opts);
        } finally {
            in.close();
        }
    }

    private void showError(final String message) {
        main.post(new Runnable() {
            @Override
            public void run() {
                progress.setVisibility(View.GONE);
                status.setText(message);
            }
        });
    }

    @Override
    protected void onDestroy() {
        worker.shutdown();
        super.onDestroy();
    }
}
