# 蝦爆 Android APP

手機桌面上的「蝦爆」圖示，點進去就是：**選品／影片庫／週報／設定** 四個分頁。

- 安裝檔：`dist/xiabao.apk`（約 50KB，可直接側載，不用上架）
- 手機需求：Android 8.0 以上（Samsung 都可以），跟電腦連同一個 Wi-Fi

## 怎麼運作

```
手機「蝦爆」APP ──(同一個 Wi-Fi，自動尋找)──▶ 電腦上的蝦爆引擎（開機自動在背景執行）
   選品、看影片、一鍵分享到蝦皮                    產生影片（AI 配音、字幕、音樂、合規檢查）
```

1. 電腦引擎每 2 秒在 Wi-Fi 裡廣播「我在這」（UDP 8767，不含密碼）；APP 同時掃描同網段的 8766 port，誰先找到用誰。
2. 第一次連線自動配對，拿到密碼後記在手機裡。為了安全，電腦已經配對過手機時，只有「電腦開機後 15 分鐘內」接受新手機。
3. 之後電腦 IP 變了也沒關係，APP 會自己重新找。
4. 「一鍵分享到蝦皮」：APP 把影片下載到手機暫存 → 說明文字自動複製 → 跳出分享選單選「蝦皮購物」。發佈、掛小橘袋、開 AI 標記仍在蝦皮 App 自己按（蝦皮不開放上傳 API，條款也禁止程式代操作）。
5. 「下載」會存到手機相簿 Movies／蝦爆。

## 為什麼影片不在手機上產生

- 影片引擎用的 AI 配音模型約 380MB、還有 OCR 檢查 QR Code／浮水印，都是 Python；手機版的 ffmpeg-kit 已在 2025 年停止維護。
- 搬到手機等於整個引擎重寫，而且每天最多 50 支會讓手機很燙、很耗電。
- 所以第一版：手機負責操作與分享，電腦負責產生。電腦只要開著，不用碰它。

## 自己打包（給 Claude／開發者）

```bash
sudo apt install aapt dalvik-exchange zipalign apksigner   # 不需要 Android Studio
XIABAO_KEYSTORE=/path/xiabao-signing.p12 XIABAO_KEYPASS=… ./build.sh
```

- 原始碼只用 Android 內建元件（Java、沒有第三方套件），所以可以不靠 Gradle 打包。
- **不要用 lambda**：dx 不會轉換 lambda，手機執行會當掉，請寫成 `new Runnable() {…}`。
- 簽章金鑰不放 Git（放在專案檔案 `android/`）。一定要用同一把金鑰，手機才能直接更新。
- 改版時把 `AndroidManifest.xml` 的 `versionCode` +1。
- 圖示：`python3 art/make_icons.py`。
