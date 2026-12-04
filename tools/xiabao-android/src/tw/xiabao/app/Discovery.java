package tw.xiabao.app;

import android.content.Context;
import android.net.ConnectivityManager;
import android.net.LinkAddress;
import android.net.LinkProperties;
import android.net.Network;
import android.net.wifi.WifiManager;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.HttpURLConnection;
import java.net.Inet4Address;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.URL;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;

/** 在同一個 Wi-Fi 裡自動找到跑著蝦爆引擎的電腦：先聽電腦的廣播，同時掃描同網段。 */
final class Discovery {
    static final int APP_PORT = 8766;
    static final int BEACON_PORT = 8767;

    private Discovery() {}

    /** 找到的話回傳 IP，找不到回傳 null。最多約 8 秒。 */
    static String find(Context ctx) {
        final AtomicReference<String> found = new AtomicReference<>();
        Thread listener = new Thread(new Runnable() { @Override public void run() { listen(ctx, found); }}, "beacon");
        listener.start();
        scan(ctx, found);
        long end = System.currentTimeMillis() + 3000;
        while (found.get() == null && System.currentTimeMillis() < end) sleep(150);
        listener.interrupt();
        return found.get();
    }

    private static void listen(Context ctx, AtomicReference<String> found) {
        WifiManager wm = (WifiManager) ctx.getApplicationContext().getSystemService(Context.WIFI_SERVICE);
        WifiManager.MulticastLock lock = null;
        DatagramSocket sock = null;
        try {
            if (wm != null) {
                lock = wm.createMulticastLock("xiabao");
                lock.setReferenceCounted(false);
                lock.acquire();
            }
            sock = new DatagramSocket(null);
            sock.setReuseAddress(true);
            sock.setBroadcast(true);
            sock.bind(new InetSocketAddress(BEACON_PORT));
            sock.setSoTimeout(500);
            byte[] buf = new byte[2048];
            long end = System.currentTimeMillis() + 9000;
            while (found.get() == null && System.currentTimeMillis() < end && !Thread.currentThread().isInterrupted()) {
                try {
                    DatagramPacket p = new DatagramPacket(buf, buf.length);
                    sock.receive(p);
                    JSONObject j = new JSONObject(new String(p.getData(), 0, p.getLength(), "UTF-8"));
                    if ("xiabao".equals(j.optString("app"))) {
                        String ip = p.getAddress().getHostAddress();
                        if (hello(ip, null) != null) found.compareAndSet(null, ip);
                    }
                } catch (java.net.SocketTimeoutException ignored) {
                } catch (Exception ignored) {
                }
            }
        } catch (Exception ignored) {
        } finally {
            if (sock != null) sock.close();
            if (lock != null && lock.isHeld()) lock.release();
        }
    }

    private static void scan(Context ctx, AtomicReference<String> found) {
        String self = wifiIp(ctx);
        if (self == null) return;
        String prefix = self.substring(0, self.lastIndexOf('.') + 1);
        ExecutorService pool = Executors.newFixedThreadPool(48);
        for (int i = 1; i < 255; i++) {
            final String ip = prefix + i;
            if (ip.equals(self)) continue;
            pool.execute(new Runnable() { @Override public void run() {
                if (found.get() != null) return;
                if (hello(ip, null, 900) != null) found.compareAndSet(null, ip);
            }});
        }
        pool.shutdown();
        try {
            long end = System.currentTimeMillis() + 7000;
            while (!pool.isTerminated() && found.get() == null && System.currentTimeMillis() < end) {
                pool.awaitTermination(150, TimeUnit.MILLISECONDS);
            }
        } catch (InterruptedException ignored) {
        }
        pool.shutdownNow();
    }

    static String wifiIp(Context ctx) {
        try {
            ConnectivityManager cm = (ConnectivityManager) ctx.getSystemService(Context.CONNECTIVITY_SERVICE);
            Network n = cm.getActiveNetwork();
            LinkProperties lp = n == null ? null : cm.getLinkProperties(n);
            if (lp == null) return null;
            for (LinkAddress la : lp.getLinkAddresses()) {
                InetAddress a = la.getAddress();
                if (a instanceof Inet4Address && !a.isLoopbackAddress() && a.isSiteLocalAddress()) return a.getHostAddress();
            }
        } catch (Exception ignored) {
        }
        return null;
    }

    static JSONObject hello(String ip, String token) {
        return hello(ip, token, 2500);
    }

    /** 問電腦「你是蝦爆嗎？」，是的話回傳電腦資訊。 */
    static JSONObject hello(String ip, String token, int timeout) {
        try {
            String q = token == null ? "" : "?t=" + java.net.URLEncoder.encode(token, "UTF-8");
            JSONObject j = new JSONObject(get("http://" + ip + ":" + APP_PORT + "/api/hello" + q, timeout));
            return "xiabao".equals(j.optString("app")) ? j : null;
        } catch (Exception e) {
            return null;
        }
    }

    static String get(String url, int timeout) throws Exception {
        HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
        c.setConnectTimeout(timeout);
        c.setReadTimeout(timeout * 2);
        c.setUseCaches(false);
        try {
            int code = c.getResponseCode();
            InputStream in = code >= 400 ? c.getErrorStream() : c.getInputStream();
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] b = new byte[4096];
            int r;
            while (in != null && (r = in.read(b)) > 0) out.write(b, 0, r);
            String body = out.toString("UTF-8");
            if (code >= 400) throw new HttpError(code, body);
            return body;
        } finally {
            c.disconnect();
        }
    }

    static final class HttpError extends Exception {
        final int code;
        final String body;

        HttpError(int code, String body) {
            super("HTTP " + code);
            this.code = code;
            this.body = body;
        }
    }

    private static void sleep(long ms) {
        try {
            Thread.sleep(ms);
        } catch (InterruptedException ignored) {
        }
    }
}
