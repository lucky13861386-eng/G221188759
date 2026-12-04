# 蝦皮短影音腳本產生器

把商品清單（Excel 或 CSV）丟進去，每件商品產生一份**蝦皮影音**用的腳本：

- 封面大字
- 分鏡表：每 3 秒一格，寫好「畫面怎麼拍／口白／字幕」，約 15～18 秒
- 影片說明文字（含分潤揭露與 hashtag，可直接複製貼上）
- 自動檢查：療效、誇大、絕對用語、外部導流字眼（網址、LINE、IG…）、蝦皮影音不允許的商品

> 只產生文字檔，**不會登入或操作任何蝦皮、FB、Threads 帳號**。影片要自己拍、自己上傳。

## 怎麼用

```bash
cd tools/shopee-video-script
pip install openpyxl          # 只有讀 .xlsx 才需要，CSV 不用
python3 video_script.py 你的商品.xlsx
```

跑完會在 `output/` 產生兩個檔：

| 檔案 | 用途 |
|---|---|
| `scripts.md` | 每件商品的分鏡表＋說明文字，照著拍就好 |
| `report.csv` | 用 Excel 開，「狀態」欄寫「要修改」的先改再拍 |

範例結果請看 [sample/example-output/scripts.md](sample/example-output/scripts.md)。

### 多帳號

同一批商品要給不同帳號拍時，每個帳號用不同的版本號，開場句、重點順序、結尾都會換，避免被當成重複內容：

```bash
python3 video_script.py 商品.xlsx --variant 0 -o output/帳號A
python3 video_script.py 商品.xlsx --variant 1 -o output/帳號B
python3 video_script.py 商品.xlsx --variant 2 -o output/帳號C
```

## 表格格式

欄位名稱不用一模一樣，程式會自己認（表頭上面有標題列也沒關係）：

| 內容 | 認得的欄位名稱（包含這些字就算） | 必填 |
|---|---|---|
| 商品名 | 商品名稱、品名、名稱、標題、name、title | ✅ |
| 價格 | 售價、特價、價格、價錢、price | |
| 商品連結 | 分潤連結、推廣連結、短網址、連結、網址、link、url | |
| 痛點 | 痛點、開場、hook | |
| 重點 | 重點、特色、賣點、優點（用「、」或「，」分開） | |
| 分類 | 分類、類別、category | |
| hashtag | hashtag、標籤、tag | |

- 只有商品名也能跑：痛點和重點會依商品類型（貓砂、逗貓、零食、碗、飲水機、梳毛、尿布墊、牽繩、睡窩…）自動套模板。
- 自己填的「痛點」「重點」會優先使用，寫得越具體，影片越不像模板。
- 認錯欄位時可以手動指定：`--name-col 欄名 --price-col 欄名 --link-col 欄名`
- 商品連結**不會**放進影片或說明文字（蝦皮影音禁止放連結），只列在腳本裡讓你掛小橘袋時對照。

## 檢查了什麼

| 類別 | 例子 | 為什麼 |
|---|---|---|
| 療效 | 治療、消炎、殺菌、除蚤、驅蟲 | 一般商品不能宣稱醫療效果；寵物驅蟲屬動物用藥 |
| 絕對用語 | 最便宜、第一、唯一、100%、保證 | 需要客觀證據，容易被認定誇大 |
| 誇大 | 立即見效、神奇、神器（提醒） | 效果描述過度 |
| 價格 | 最低價、破盤價、免費送 | 蝦皮價格會變動 |
| 外部導流 | 網址、QR code、LINE、IG、抖音、小紅書 | 蝦皮影音社群守則禁止導流到其他平台 |
| 灌互動 | 按讚送、留言抽 | 屬於操弄互動數據 |
| 違禁商品 | 電子煙、酒、刀械、情趣用品、仿冒品 | 蝦皮影音不能拍 |

這是提醒工具，不是法律意見。規則參考蝦皮影音社群守則（[Shopee Video Community Guidelines](https://help.shopee.sg/portal/10/article/171845-Shopee%20Community%20Guidelines%20%28Video%29)）與台灣食安法、化粧品法、動物用藥品管理法對廣告的規範；蝦皮隨時可能改規則，以官方公告為準。

## 拍攝守則（每份 scripts.md 最上面都會印）

- 全部自己拍實品，不用其他平台的影片、截圖或浮水印
- 影片和說明文字都不放網址、QR code、聯絡方式
- 小橘袋只掛影片裡真的有示範的商品
- 不買自己小橘袋裡的商品，不用「按讚送」換互動
- 同一帳號不要同一天大量發片

## 測試

```bash
cd tools/shopee-video-script
python3 -m unittest -v
```

要新增商品類型，改 `video_script.py` 裡的 `TEMPLATES`；要加禁用詞，改 `BANNED_RULES`。改完跑一次測試，`test_templates_are_clean` 會確認模板本身沒有禁用詞。
