package com.eslamhassan.roadinspection;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;

/**
 * Port of the project's severity rule (app/severity.py in the repository), kept
 * identical on purpose so the phone and the web app report the same number for
 * the same detections.
 *
 * RDD2022 has no severity labels. This is not a trained classifier: it is an
 * explicit rule over four inputs the specification names - damage type, box area
 * relative to the frame, confidence, and how many defects were found. The
 * constants below are the same ones the Python module documents.
 */
public class Severity {

    public static final double AREA_FULL_SCALE = 0.10;
    public static final double COUNT_FULL_SCALE = 6.0;
    public static final double WEIGHT_RISK = 0.40;
    public static final double WEIGHT_AREA = 0.30;
    public static final double WEIGHT_COUNT = 0.15;
    public static final double WEIGHT_VARIETY = 0.15;
    public static final double POTHOLE_CONFIDENCE_FLOOR = 0.50;
    public static final double AREA_MEDIUM_FLOOR = 0.05;

    public static double classRisk(String code) {
        if ("D40".equals(code)) return 1.00;
        if ("D20".equals(code)) return 0.80;
        if ("D10".equals(code)) return 0.55;
        if ("D00".equals(code)) return 0.50;
        return 0.5;
    }

    public static String levelFor(double score) {
        if (score >= 55.0) return "High";
        if (score >= 30.0) return "Medium";
        return "Low";
    }

    public static int order(String level) {
        if ("High".equals(level)) return 2;
        if ("Medium".equals(level)) return 1;
        return 0;
    }

    public static String recommendation(String level) {
        if ("High".equals(level)) {
            return "Prioritise this location for a site inspection. Consider temporary warning signs "
                    + "or a temporary repair until a permanent one is scheduled, and re-inspect after repair.";
        }
        if ("Medium".equals(level)) {
            return "Add this location to the routine maintenance schedule and re-inspect it within the "
                    + "next maintenance cycle. No emergency action is implied by this level alone.";
        }
        return "No immediate action is indicated. Keep the record for periodic monitoring so that "
                + "repeated reports at the same location can be noticed later.";
    }

    public static class Assessment {
        public final double score;
        public final String level;
        public final double areaRatio;
        public final List<String> reasons;

        Assessment(double score, String level, double areaRatio, List<String> reasons) {
            this.score = score;
            this.level = level;
            this.areaRatio = areaRatio;
            this.reasons = reasons;
        }

        public String recommendation() {
            return Severity.recommendation(level);
        }
    }

    public static Assessment assess(List<Detector.Detection> detections, int imageWidth, int imageHeight) {
        List<String> reasons = new ArrayList<>();
        double imageArea = Math.max(1.0, (double) imageWidth * (double) imageHeight);

        if (detections.isEmpty()) {
            reasons.add("No damage was detected in this frame above the confidence threshold.");
            return new Assessment(0.0, "Low", 0.0, reasons);
        }

        double areaSum = 0.0;
        double bestRisk = 0.0;
        Set<String> classes = new HashSet<>();
        Detector.Detection mostConfident = detections.get(0);

        for (Detector.Detection d : detections) {
            areaSum += (double) d.box.width() * (double) d.box.height();
            bestRisk = Math.max(bestRisk, classRisk(d.label) * d.confidence);
            classes.add(d.label);
            if (d.confidence > mostConfident.confidence) mostConfident = d;
        }

        double areaRatio = Math.min(1.0, areaSum / imageArea);
        double areaScore = Math.min(1.0, areaRatio / AREA_FULL_SCALE);
        double countScore = Math.min(1.0, detections.size() / COUNT_FULL_SCALE);
        double varietyScore = classes.size() / 4.0;

        double score = 100.0 * (WEIGHT_RISK * bestRisk + WEIGHT_AREA * areaScore
                + WEIGHT_COUNT * countScore + WEIGHT_VARIETY * varietyScore);

        reasons.add(String.format(java.util.Locale.US,
                "Damage covers %.1f%% of the frame (%d detection(s) above the confidence threshold).",
                areaRatio * 100.0, detections.size()));
        if (classes.contains("D40")) {
            reasons.add("A pothole (D40) was detected, the highest-risk category in this model.");
        }
        if (classes.contains("D20")) {
            reasons.add("Alligator cracking (D20) was detected, which indicates surface failure rather than a single crack.");
        }
        if (classes.size() > 1) {
            reasons.add(classes.size() + " different damage categories appear in the same frame.");
        }
        reasons.add(String.format(java.util.Locale.US, "Most confident detection: %s at %.0f%% confidence.",
                mostConfident.label, mostConfident.confidence * 100.0));

        String level = levelFor(score);

        boolean confidentPothole = false;
        for (Detector.Detection d : detections) {
            if ("D40".equals(d.label) && d.confidence >= POTHOLE_CONFIDENCE_FLOOR) confidentPothole = true;
        }
        if (confidentPothole && order(level) < order("High")) {
            level = "High";
            reasons.add("A pothole was detected with at least 50% confidence, which raises this frame to High regardless of its area.");
        }
        if (areaRatio >= AREA_MEDIUM_FLOOR && order(level) < order("Medium")) {
            level = "Medium";
            reasons.add("Damage covers at least 5% of the frame, which is at least Medium.");
        }

        return new Assessment(score, level, areaRatio, reasons);
    }
}
