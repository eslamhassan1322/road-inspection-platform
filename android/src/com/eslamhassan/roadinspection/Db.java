package com.eslamhassan.roadinspection;

import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.database.sqlite.SQLiteOpenHelper;

import java.util.ArrayList;
import java.util.List;

/**
 * Local storage for one inspection.
 *
 * The column names and types are copied from the web application's schema
 * (app/database.py, CREATE TABLE inspections) so a record made on the phone and a
 * record made in the browser mean the same thing by the same name. This app stores
 * a subset of that table - no survey, no defect register, no resolution workflow -
 * but every column it does store has the web app's name and type.
 *
 * Coordinates follow the same rule as the web app: written only when they came from
 * the photo's EXIF block or the phone's own fix, NULL otherwise, and gps_source says
 * which of the two it was.
 */
public class Db extends SQLiteOpenHelper {

    private static final String NAME = "inspections.db";
    private static final int VERSION = 5;

    public Db(Context context) {
        super(context, NAME, null, VERSION);
    }

    @Override
    public void onCreate(SQLiteDatabase db) {
        db.execSQL("CREATE TABLE inspections ("
                + "id INTEGER PRIMARY KEY AUTOINCREMENT,"
                + "created_at TEXT NOT NULL,"
                + "source_type TEXT NOT NULL,"
                + "source_name TEXT NOT NULL,"
                + "model_weights TEXT,"
                + "imgsz INTEGER,"
                + "conf_threshold REAL,"
                + "iou_threshold REAL,"
                + "image_width INTEGER,"
                + "image_height INTEGER,"
                + "detection_count INTEGER NOT NULL,"
                + "severity_level TEXT NOT NULL,"
                + "severity_score REAL NOT NULL,"
                + "severity_reasons TEXT,"
                + "recommendation TEXT,"
                + "latitude REAL,"
                + "longitude REAL,"
                + "gps_source TEXT,"
                + "district TEXT,"
                + "model_version TEXT,"
                + "dataset_version TEXT,"
                + "checkpoint_id TEXT,"
                + "detections TEXT)");
    }

    @Override
    public void onUpgrade(SQLiteDatabase db, int oldVersion, int newVersion) {
        db.execSQL("DROP TABLE IF EXISTS inspections");
        onCreate(db);
    }

    public long save(String createdAt, String sourceName, String modelWeights, int imgsz,
                     float confThreshold, float iouThreshold, int imageWidth, int imageHeight,
                     int detectionCount, String severityLevel, double severityScore,
                     String severityReasons, String recommendation,
                     Double latitude, Double longitude, String gpsSource, String district,
                     String modelVersion, String datasetVersion, String checkpointId,
                     String detectionsJson) {
        ContentValues v = new ContentValues();
        v.put("created_at", createdAt);
        v.put("source_type", "image");
        v.put("source_name", sourceName);
        v.put("model_weights", modelWeights);
        v.put("imgsz", imgsz);
        v.put("conf_threshold", confThreshold);
        v.put("iou_threshold", iouThreshold);
        v.put("image_width", imageWidth);
        v.put("image_height", imageHeight);
        v.put("detection_count", detectionCount);
        v.put("severity_level", severityLevel);
        v.put("severity_score", severityScore);
        v.put("severity_reasons", severityReasons);
        v.put("recommendation", recommendation);
        if (latitude != null && longitude != null) {
            v.put("latitude", latitude);
            v.put("longitude", longitude);
            v.put("gps_source", gpsSource);
        } else {
            v.putNull("latitude");
            v.putNull("longitude");
            v.putNull("gps_source");
        }
        if (district != null && district.trim().length() > 0) {
            v.put("district", district.trim());
        } else {
            v.putNull("district");
        }
        v.put("model_version", modelVersion);
        v.put("dataset_version", datasetVersion);
        v.put("checkpoint_id", checkpointId);
        v.put("detections", detectionsJson);
        return getWritableDatabase().insert("inspections", null, v);
    }

    public List<String> recent(int limit) {
        List<String> rows = new ArrayList<>();
        Cursor c = getReadableDatabase().query("inspections",
                new String[]{"created_at", "detection_count", "severity_level", "severity_score",
                        "source_name", "latitude", "longitude", "gps_source", "district",
                        "model_version", "checkpoint_id"},
                null, null, null, null, "id DESC", String.valueOf(limit));
        try {
            while (c.moveToNext()) {
                String place;
                if (c.isNull(5)) {
                    place = "no position recorded";
                } else {
                    place = String.format(java.util.Locale.US, "%.5f, %.5f (%s)",
                            c.getDouble(5), c.getDouble(6), c.getString(7));
                }
                String district = c.isNull(8) ? "" : " - " + c.getString(8);
                rows.add(c.getString(0) + "   [" + c.getString(2) + " "
                        + String.format(java.util.Locale.US, "%.0f", c.getDouble(3)) + "]\n"
                        + c.getInt(1) + " detection(s) - " + c.getString(4) + district + "\n"
                        + place + "\nmodel " + c.getString(9) + "  ckpt " + c.getString(10));
            }
        } finally {
            c.close();
        }
        return rows;
    }
}
