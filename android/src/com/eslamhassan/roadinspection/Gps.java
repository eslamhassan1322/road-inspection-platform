package com.eslamhassan.roadinspection;

import android.Manifest;
import android.content.Context;
import android.content.pm.PackageManager;
import android.location.Location;
import android.location.LocationManager;
import android.media.ExifInterface;
import android.net.Uri;

import java.io.InputStream;
import java.util.List;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

/**
 * Coordinates for an inspection, and where they came from.
 *
 * Two rules, the same ones the web app documents: a coordinate is stored only when
 * it actually exists - from the photo's own EXIF GPS block or from the phone's own
 * location fix - and anything else is null. Nothing here invents a position.
 */
public class Gps {

    public static final String SOURCE_EXIF = "exif";
    public static final String SOURCE_DEVICE = "device";

    public static class Fix {
        public final double latitude;
        public final double longitude;
        public final String source;

        Fix(double latitude, double longitude, String source) {
            this.latitude = latitude;
            this.longitude = longitude;
            this.source = source;
        }
    }

    /** GPS written by the camera into the photo itself, or null when it is absent. */
    public static Fix fromPhotoExif(Context context, Uri uri) {
        InputStream in = null;
        try {
            in = context.getContentResolver().openInputStream(uri);
            if (in == null) return null;
            ExifInterface exif = new ExifInterface(in);
            float[] latLong = new float[2];
            if (!exif.getLatLong(latLong)) return null;
            double lat = latLong[0];
            double lon = latLong[1];
            if (!valid(lat, lon)) return null;
            return new Fix(lat, lon, SOURCE_EXIF);
        } catch (Exception e) {
            return null;
        } finally {
            try {
                if (in != null) in.close();
            } catch (Exception ignored) { }
        }
    }

    /**
     * The phone's own position, or null when permission is refused or no fix exists.
     * Waits briefly for a fresh fix when no last-known position is cached.
     */
    public static Fix deviceFix(Context context, long waitMs) {
        if (context.checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) != PackageManager.PERMISSION_GRANTED
                && context.checkSelfPermission(Manifest.permission.ACCESS_COARSE_LOCATION) != PackageManager.PERMISSION_GRANTED) {
            return null;
        }
        LocationManager manager = (LocationManager) context.getSystemService(Context.LOCATION_SERVICE);
        if (manager == null) return null;

        Location best = null;
        try {
            List<String> providers = manager.getProviders(true);
            for (String provider : providers) {
                Location candidate = manager.getLastKnownLocation(provider);
                if (candidate != null && (best == null || candidate.getTime() > best.getTime())) {
                    best = candidate;
                }
            }
        } catch (SecurityException e) {
            return null;
        }

        if (best == null) {
            best = requestSingleFix(manager, waitMs);
        }
        if (best == null) return null;
        if (!valid(best.getLatitude(), best.getLongitude())) return null;
        return new Fix(best.getLatitude(), best.getLongitude(), SOURCE_DEVICE);
    }

    @SuppressWarnings("deprecation")
    private static Location requestSingleFix(LocationManager manager, long waitMs) {
        final CountDownLatch latch = new CountDownLatch(1);
        final Location[] result = new Location[1];
        android.location.LocationListener listener = new android.location.LocationListener() {
            @Override
            public void onLocationChanged(Location location) {
                result[0] = location;
                latch.countDown();
            }

            @Override
            public void onStatusChanged(String provider, int status, android.os.Bundle extras) { }

            @Override
            public void onProviderEnabled(String provider) { }

            @Override
            public void onProviderDisabled(String provider) { }
        };
        try {
            String provider = manager.isProviderEnabled(LocationManager.GPS_PROVIDER)
                    ? LocationManager.GPS_PROVIDER
                    : LocationManager.NETWORK_PROVIDER;
            manager.requestSingleUpdate(provider, listener, android.os.Looper.getMainLooper());
            latch.await(waitMs, TimeUnit.MILLISECONDS);
            manager.removeUpdates(listener);
        } catch (Exception e) {
            return null;
        }
        return result[0];
    }

    public static boolean valid(double latitude, double longitude) {
        return latitude >= -90.0 && latitude <= 90.0 && longitude >= -180.0 && longitude <= 180.0;
    }
}
