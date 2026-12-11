package com.eslamhassan.roadinspection;

import android.content.Context;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.util.LinkedHashMap;
import java.util.Map;

/**
 * What produced a detection, recorded with every inspection so an old record can
 * always be traced back to the model and the dataset that made it.
 *
 * The values come from assets/model_info.txt, which export_from_pt.py writes next
 * to the model. Nothing here is hard-coded: if the file says nothing, the fields
 * are empty rather than invented.
 */
public class ModelInfo {

    public final String modelVersion;
    public final String datasetVersion;
    public final String checkpointId;
    public final String description;
    public final boolean placeholder;

    private ModelInfo(Map<String, String> values) {
        modelVersion = values.get("model_version") == null ? "" : values.get("model_version").trim();
        datasetVersion = values.get("dataset_version") == null ? "" : values.get("dataset_version").trim();
        checkpointId = values.get("checkpoint_id") == null ? "" : values.get("checkpoint_id").trim();
        String desc = values.get("description");
        description = desc == null ? "" : desc.trim();
        placeholder = "true".equalsIgnoreCase(String.valueOf(values.get("placeholder")).trim());
    }

    public static ModelInfo load(Context context, String assetName) {
        Map<String, String> values = new LinkedHashMap<>();
        BufferedReader reader = null;
        try {
            reader = new BufferedReader(new InputStreamReader(context.getAssets().open(assetName), "UTF-8"));
            String line;
            while ((line = reader.readLine()) != null) {
                int eq = line.indexOf('=');
                if (eq <= 0) continue;
                values.put(line.substring(0, eq).trim().toLowerCase(java.util.Locale.US), line.substring(eq + 1).trim());
            }
        } catch (IOException e) {
            // An unreadable file leaves every field empty on purpose.
        } finally {
            try {
                if (reader != null) reader.close();
            } catch (IOException ignored) { }
        }
        return new ModelInfo(values);
    }

    /** One line for the screen: what is loaded, and whether it is a stand-in. */
    public String banner() {
        StringBuilder sb = new StringBuilder();
        sb.append("Model ").append(modelVersion.length() == 0 ? "unknown version" : modelVersion);
        if (checkpointId.length() > 0) sb.append("  |  checkpoint ").append(checkpointId);
        sb.append("\nDataset: ").append(datasetVersion.length() == 0 ? "not recorded" : datasetVersion);
        if (placeholder) sb.append("\nPLACEHOLDER BUILD - not a trained road-damage model");
        if (description.length() > 0) sb.append("\n").append(description);
        return sb.toString();
    }
}
