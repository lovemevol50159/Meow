# 台股 100 萬模擬交易系統（雲端自動排程 ＋ 手機固定連結儀表板 ＋ 選用 LINE 推播）

> **重要聲明**：本程式僅供**程式開發學習、量化策略模擬驗證與做帳流程測試**使用，所有初始金額（預設新台幣 1,000,000 元）皆為**程式內部假設測試資金**，不涉及任何真實貨幣、加密貨幣或券商自動下單，亦不構成投資建議。

---

## 一、最快看長相（不用設定任何東西）

直接打開壓縮檔內的 **`preview_demo/dashboard_standalone.html`**（用 Chrome／Edge／Safari 開啟即可），就能先體驗手機版儀表板的互動淨值曲線、AI 推薦分數、買賣成交金額與風控明細。

---

## 二、取得你的「免費永久固定連結」（約 5 分鐘，電腦關機也自動更新）

整體架構：
**GitHub 私人專案（GitHub Actions 每週一至五 15:17 自動跑） → 更新 `data/tw_trading_ledger.db` 與 `public/` 網頁 → Cloudflare Pages 自動重發至固定網址 `https://<你的專案名稱>.pages.dev`**。

> 為什麼推薦 **Cloudflare Pages** 而不是 GitHub Pages？因為 **GitHub Free 方案的 GitHub Pages 免費版只支援公開（Public）專案**；Cloudflare Pages 免費版支援**私人（Private）GitHub 專案**，提供無限流量、每月 500 次建置（本系統每月約 22 次），免綁信用卡。

### 步驟 1｜上傳專案到 GitHub 私人專案（Private Repo）
1. 登入 GitHub，按右上角 **New repository**。
2. 取名（例如 `tw-paper-trader`），選擇 **Private（私人）**，按 **Create repository**。
3. 把本資料夾所有檔案上傳上去（含 `.github/workflows/daily_paper_line.yml`、`public/`、`main.py` 等）。
   - **提醒**：`line_config.json` 與 `.env` 絕對不要上傳；如果使用網頁直接拖拉上傳，請留意 `.github` 資料夾要完整上傳（用 Git 指令或 GitHub Desktop 最不容易漏掉隱藏資料夾）。
4. 到 Repo 的 **Settings → Actions → General → Workflow permissions**，確認已勾選 **Read and write permissions**（否則自動更新帳本寫回 GitHub 時會被拒絕）。

### 步驟 2｜連結 Cloudflare Pages 取得固定網址
1. 免費註冊並登入 **Cloudflare Dashboard**（`https://dash.cloudflare.com/`）。
2. 左側點選 **Workers & Pages** → **Create application** → **Pages**（若頁面改版看到下方 *Continue to Pages* 連結，點進去即可）→ **Connect to Git** / **Import an existing Git repository**。
3. 授權並選擇剛建立的私人 GitHub Repo，Branch 維持 **`main`**。
4. 建置設定填入：
   - **Framework preset**：`None`
   - **Build command**：留空，或填 `exit 0`
   - **Build output directory**：`public`
5. 按 **Save and Deploy**。約 30 秒後就會拿到你的固定網址：**`https://<專案名稱>.pages.dev`**（之後永遠同一個連結！）。

### 步驟 3｜立即跑第一次雲端結算（不用等到明天收盤）
1. 回到 GitHub Repo 的 **Actions** 分頁，點選 **TW Paper Trader Daily Cloud Update**。
2. 按右邊 **Run workflow** 觸發第一次執行（約 1 分鐘完成）。
3. 完成後等約 30 秒，用手機打開你的 `https://<專案名稱>.pages.dev`（可點「加入主畫面」像 App 一樣點開！），就能看到最新 AI 買賣與詳細成交金額。

### 步驟 4（強烈建議）｜幫固定連結加上只有你能開的登入鎖
Cloudflare Pages 產生的網址只要知道連結的人都能開。若不想被其他人看到：
1. 在 Cloudflare **Workers & Pages** 點進你的 Pages 專案。
2. 進入 **Settings** → **Enable Access**（Cloudflare Zero Trust 免費版支援 50 人以下，設定 Email 驗證碼登入，只需設定一次）。

### 步驟 5（選用）｜想在 LINE 順便收到可點擊的固定連結
如果希望每天 15:17 收盤算完後，LINE 也順便跳一則訊息並附上你的固定連結：
- 到 GitHub Repo 的 **Settings → Secrets and variables → Actions → New repository secret** 新增：
  - `DASHBOARD_URL`：你的固定網址（例如 `https://tw-paper-trader.pages.dev`）
  - `LINE_CHANNEL_ACCESS_TOKEN`：LINE Developers 的 long-lived token
  - `LINE_USER_ID`：你的 User ID（`U` 開頭 33 碼）
- **完全不設 LINE 也可以**：缺少 LINE 金鑰時程式只會印出提示並安全略過，**不會影響雲端排程與固定網頁更新**。

---

## 三、手機固定連結頁面包含哪些內容？

| 分頁 | 可查看資訊 |
| :--- | :--- |
| **總覽** | 總資產、今日／累計損益、可用現金、市值、回撤、摩擦成本、30 日觀察標尺、互動淨值／回撤曲線、最新交易日 AI 買賣與持股明細 |
| **交易明細** | 可篩選「全部／買進／賣出」與搜尋代碼股名；每筆皆列出 **成交金額、股數、含滑價成交價、手續費、證交稅、滑價成本、實際支出／入帳金額、已實現損益、T+2 交割日、AI 評分與下單理由** |
| **AI 推薦** | 可切換歷史交易日，查看當日 AI 評分排行、建議動作（買進／觀望／賣出）、四大因子條（趨勢／動能／量能／風控）與理由 |
| **風控帳務** | 資金守恆稽核（PASS/FAIL）、T+2 待交割明細、風控攔截／停損／停利事件與推播紀錄 |

> `public/_headers` 已設定 `data.json` 不做快取（`no-store`），每次在手機點開連結或按右上角「↻ 更新」都能立即看到最新數據。

---

## 四、本機常用指令（選用）

| 指令 | 說明 |
| :--- | :--- |
| `python main.py --mode demo --dry-run-line` | 離線壓力測試，重新產生 `preview_demo/dashboard_standalone.html` |
| `python main.py --mode build-dashboard` | 從目前 `data/tw_trading_ledger.db` 重建 `public/` 網頁 |
| `python main.py --mode paper` | 執行單日真實台股盤後運算並更新 `public/` |
| `python main.py --mode backtest --period 1y` | 抓取近 1 年真實台股日線回測並產生回測網頁 |
| `python main.py --mode paper --reset` | 備份舊帳本並重置模擬本金回 100 萬 |

### 補充提醒
* GitHub Actions 排程設在 `'17 7 * * 1-5'`（台灣時間週一至五 **15:17**），避開整點尖峰延遲，並留給台股 13:30 收盤後 `yfinance` 更新日線的緩衝。
* 國定假日與颱風休市可依證交所官方公告填入 `config.json` 的 `calendar.twse_holidays`（`"YYYY-MM-DD"`）；就算漏填，遇到休市日沒有新日線 K 棒，系統同日去重也會自動跳過重複下單。
