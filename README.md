# HK AO / JRE 每日備考詳細資料庫（GitHub 自動累積版）

專為準備香港特別行政區政務主任（AO）聯合招聘考試（JRE）及面試設計。每日香港時間朝早 06:00 由 GitHub Actions 自動抓取香港官方新聞與港聞，透過 Gemini AI 梳理為五大溫習板塊並持續累積。

## 快速啟用步驟
1. 將本資料夾所有檔案上傳至你的 GitHub Repository。
2. 前往 [Google AI Studio](https://aistudio.google.com/apikey) 申請免費的 **Gemini API Key**。
3. 在 GitHub Repo 的 **Settings → Secrets and variables → Actions** 新增 Secret：
   - Name: `GEMINI_API_KEY`
   - Secret: 貼上你的 API Key
4. 在 GitHub Repo 的 **Settings → Pages**，將 Source 設為 `Deploy from a branch`，Branch 選 `main` / `/ (root)` 並 Save，即可取得專屬網站連結。
5. 前往 **Actions** 分頁，點選 `Daily HK AO/JRE Database Update` → **Run workflow** 即可立即測試！
