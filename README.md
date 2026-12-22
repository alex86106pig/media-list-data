# media-list-data

Our Media List 的資料（公開，任何人可讀；只有持有 token 的人能寫入）。
網站：https://alex86106pig.github.io/media-list/

- `games.json`：遊戲清單與遊戲頁的設定
- `steam.json`：Steam 的遊玩時數、成就等，由 `.github/workflows/steam.yml` 每 6 小時更新（程式：`tools/steam_sync.py`），不要手動改
- `steam-request.json`：網頁按「立即更新」時寫入，用來觸發上面的更新
- `media.json`：所有作品與共用設定（選項清單、顏色、Tier 分級、名稱與頭像）
- `covers/`：封面圖（400px 寬 webp）
- `avatars/`：頭像

由網頁自動寫入，每次修改一個 commit，可從歷史紀錄還原。
這個 repo 是公開的：不要把金鑰、token 或其他機密寫進來（TMDB 金鑰只存在各自裝置的瀏覽器）。

## Steam 更新用的 Secrets

Settings → Secrets and variables → Actions：

- `STEAM_API_KEY`：Steam Web API 金鑰
- `STEAM_ID`：17 位數 SteamID（或自訂網址名稱）
- `STEAM_EXCLUDE`（選填）：不想出現在遊戲庫清單的 Steam 編號，用逗號分開

遊戲庫清單、遊玩日期（第一次與最近一次，只到日期）要在網頁設定打開才會輸出。
