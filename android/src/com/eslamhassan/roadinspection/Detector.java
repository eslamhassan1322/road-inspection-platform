package com.eslamhassan.roadinspection;

import android.content.Context;
import android.content.res.AssetFileDescriptor;
import android.graphics.Bitmap;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.RectF;
import android.graphics.Typeface;

import org.tensorflow.lite.Interpreter;

import java.io.BufferedReader;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStreamReader;
import java.nio.ByteBuffer;
import java.nio.ByteOrder;
import java.nio.MappedByteBuffer;
import java.nio.channels.FileChannel;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.List;

/** Runs the road-damage detector entirely on the device. No network, no server. */
public class Detector {

    public static final int INPUT_SIZE = 640;
    public static final float CONF_THRESHOLD = 0.25f;
    public static final float IOU_THRESHOLD = 0.45f;

    public static class Detection {
        public final int classId;
        public final String label;
        public final float confidence;
        public final RectF box;

        Detection(int classId, String label, float confidence, RectF box) {
            this.classId = classId;
            this.label = label;
            this.confidence = confidence;
            this.box = box;
        }
    }

    public static class Result {
        public final List<Detection> detections;
        public final Bitmap annotated;
        public final int imageWidth;
        public final int imageHeight;
        public final long inferenceMs;

        Result(List<Detection> detections, Bitmap annotated, int w, int h, long ms) {
            this.detections = detections;
            this.annotated = annotated;
            this.imageWidth = w;
            this.imageHeight = h;
            this.inferenceMs = ms;
        }
    }

    private final Interpreter interpreter;
    private final List<String> labels;
    private final ByteBuffer inputBuffer;
    private final float[][][] output;
    private final int numClasses;
    private final int numAnchors;

    public Detector(Context context, String modelAsset, String labelsAsset) throws IOException {
        MappedByteBuffer model = loadModel(context, modelAsset);
        Interpreter.Options options = new Interpreter.Options();
        options.setNumThreads(Math.max(1, Math.min(4, Runtime.getRuntime().availableProcessors())));
        interpreter = new Interpreter(model, options);
        labels = loadLabels(context, labelsAsset);

        int[] inShape = interpreter.getInputTensor(0).shape();   // [1, 3, 640, 640]
        int[] outShape = interpreter.getOutputTensor(0).shape(); // [1, 4 + classes, anchors]
        if (inShape.length != 4 || inShape[2] != INPUT_SIZE || inShape[3] != INPUT_SIZE) {
            throw new IOException("Unexpected model input shape");
        }
        if (outShape.length != 3) {
            throw new IOException("Unexpected model output shape");
        }
        numClasses = outShape[1] - 4;
        numAnchors = outShape[2];
        if (numClasses <= 0) {
            throw new IOException("Model reports no classes");
        }
        output = new float[1][outShape[1]][numAnchors];
        inputBuffer = ByteBuffer.allocateDirect(4 * 3 * INPUT_SIZE * INPUT_SIZE);
        inputBuffer.order(ByteOrder.nativeOrder());
    }

    public int getNumClasses() {
        return numClasses;
    }

    public int getLabelCount() {
        return labels.size();
    }

    public Result detect(Bitmap source) {
        long start = System.currentTimeMillis();
        int w = source.getWidth();
        int h = source.getHeight();

        float scale = Math.min(INPUT_SIZE / (float) w, INPUT_SIZE / (float) h);
        int newW = Math.max(1, Math.round(w * scale));
        int newH = Math.max(1, Math.round(h * scale));
        int padX = (INPUT_SIZE - newW) / 2;
        int padY = (INPUT_SIZE - newH) / 2;

        Bitmap letterboxed = Bitmap.createBitmap(INPUT_SIZE, INPUT_SIZE, Bitmap.Config.ARGB_8888);
        Canvas canvas = new Canvas(letterboxed);
        canvas.drawColor(Color.rgb(114, 114, 114));
        Bitmap scaled = Bitmap.createScaledBitmap(source, newW, newH, true);
        canvas.drawBitmap(scaled, padX, padY, null);

        int[] pixels = new int[INPUT_SIZE * INPUT_SIZE];
        letterboxed.getPixels(pixels, 0, INPUT_SIZE, 0, 0, INPUT_SIZE, INPUT_SIZE);

        inputBuffer.rewind();
        for (int ch = 0; ch < 3; ch++) {
            int shift = (ch == 0) ? 16 : (ch == 1) ? 8 : 0;
            for (int i = 0; i < pixels.length; i++) {
                inputBuffer.putFloat(((pixels[i] >> shift) & 0xFF) / 255.0f);
            }
        }

        interpreter.run(inputBuffer, output);
        long elapsed = System.currentTimeMillis() - start;

        // Some TFLite exports emit box coordinates normalised to 0..1, others in pixels.
        // Detect which one this model uses instead of assuming.
        float maxCoord = 0f;
        for (int a = 0; a < numAnchors; a++) {
            for (int k = 0; k < 4; k++) {
                float v = output[0][k][a];
                if (v > maxCoord) maxCoord = v;
            }
        }
        boolean normalised = maxCoord <= 2.0f;
        float coordScale = normalised ? INPUT_SIZE : 1f;

        List<Detection> candidates = new ArrayList<>();
        for (int a = 0; a < numAnchors; a++) {
            int bestClass = -1;
            float bestScore = 0f;
            for (int c = 0; c < numClasses; c++) {
                float s = output[0][4 + c][a];
                if (s > bestScore) {
                    bestScore = s;
                    bestClass = c;
                }
            }
            if (bestClass < 0 || bestScore < CONF_THRESHOLD) continue;

            float cx = output[0][0][a] * coordScale;
            float cy = output[0][1][a] * coordScale;
            float bw = output[0][2][a] * coordScale;
            float bh = output[0][3][a] * coordScale;

            float x1 = (cx - bw / 2f - padX) / scale;
            float y1 = (cy - bh / 2f - padY) / scale;
            float x2 = (cx + bw / 2f - padX) / scale;
            float y2 = (cy + bh / 2f - padY) / scale;

            RectF box = new RectF(
                    Math.max(0f, Math.min(w, x1)),
                    Math.max(0f, Math.min(h, y1)),
                    Math.max(0f, Math.min(w, x2)),
                    Math.max(0f, Math.min(h, y2)));
            if (box.width() < 2f || box.height() < 2f) continue;

            String label = bestClass < labels.size() ? labels.get(bestClass) : ("class " + bestClass);
            candidates.add(new Detection(bestClass, label, bestScore, box));
        }

        List<Detection> kept = nonMaxSuppression(candidates);
        Bitmap annotated = draw(source, kept);
        return new Result(kept, annotated, w, h, elapsed);
    }

    private static List<Detection> nonMaxSuppression(List<Detection> input) {
        Collections.sort(input, new Comparator<Detection>() {
            @Override
            public int compare(Detection a, Detection b) {
                return Float.compare(b.confidence, a.confidence);
            }
        });
        List<Detection> kept = new ArrayList<>();
        for (Detection d : input) {
            boolean keep = true;
            for (Detection k : kept) {
                if (iou(d.box, k.box) > IOU_THRESHOLD) {
                    keep = false;
                    break;
                }
            }
            if (keep) kept.add(d);
        }
        return kept;
    }

    private static float iou(RectF a, RectF b) {
        float left = Math.max(a.left, b.left);
        float top = Math.max(a.top, b.top);
        float right = Math.min(a.right, b.right);
        float bottom = Math.min(a.bottom, b.bottom);
        float inter = Math.max(0f, right - left) * Math.max(0f, bottom - top);
        if (inter <= 0f) return 0f;
        float union = a.width() * a.height() + b.width() * b.height() - inter;
        return union <= 0f ? 0f : inter / union;
    }

    private static Bitmap draw(Bitmap source, List<Detection> detections) {
        Bitmap copy = source.copy(Bitmap.Config.ARGB_8888, true);
        Canvas canvas = new Canvas(copy);
        float stroke = Math.max(3f, Math.min(copy.getWidth(), copy.getHeight()) / 180f);
        Paint box = new Paint();
        box.setStyle(Paint.Style.STROKE);
        box.setStrokeWidth(stroke);
        Paint text = new Paint();
        text.setTextSize(Math.max(18f, Math.min(copy.getWidth(), copy.getHeight()) / 28f));
        text.setTypeface(Typeface.DEFAULT_BOLD);
        text.setAntiAlias(true);

        for (Detection d : detections) {
            int color = colorFor(d.classId);
            box.setColor(color);
            canvas.drawRect(d.box, box);
            String caption = d.label + " " + Math.round(d.confidence * 100) + "%";
            float pad = stroke * 2f;
            float ty = Math.max(text.getTextSize(), d.box.top - pad);
            float tw = text.measureText(caption);
            Paint bg = new Paint();
            bg.setColor(color);
            canvas.drawRect(d.box.left, ty - text.getTextSize(), d.box.left + tw + pad * 2, ty + pad, bg);
            text.setColor(Color.WHITE);
            canvas.drawText(caption, d.box.left + pad, ty, text);
        }
        return copy;
    }

    private static int colorFor(int classId) {
        int[] palette = {0xFFD32F2F, 0xFFF57C00, 0xFF7B1FA2, 0xFF00796B, 0xFF1976D2, 0xFF388E3C};
        return palette[Math.abs(classId) % palette.length];
    }

    private static MappedByteBuffer loadModel(Context context, String assetName) throws IOException {
        AssetFileDescriptor fd = context.getAssets().openFd(assetName);
        FileInputStream stream = new FileInputStream(fd.getFileDescriptor());
        try {
            FileChannel channel = stream.getChannel();
            return channel.map(FileChannel.MapMode.READ_ONLY, fd.getStartOffset(), fd.getDeclaredLength());
        } finally {
            stream.close();
            fd.close();
        }
    }

    private static List<String> loadLabels(Context context, String assetName) throws IOException {
        List<String> out = new ArrayList<>();
        BufferedReader reader = new BufferedReader(new InputStreamReader(context.getAssets().open(assetName), "UTF-8"));
        try {
            String line;
            while ((line = reader.readLine()) != null) {
                if (line.trim().length() > 0) out.add(line.trim());
            }
        } finally {
            reader.close();
        }
        return out;
    }
}
