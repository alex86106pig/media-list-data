# media-list-data

Our Media List 的資料（公開，任何人可讀；只有持有 token 的人能寫入）。
網站：https://alex86106pig.github.io/media-list/

- `media.json`：所有作品與共用設定（選項清單、顏色、Tier 分級、名稱與頭像）
- `covers/`：封面圖（400px 寬 webp）
- `avatars/`：頭像

由網頁自動寫入，每次修改一個 commit，可從歷史紀錄還原。
這個 repo 是公開的：不要把金鑰、token 或其他機密寫進來（TMDB 金鑰只存在各自裝置的瀏覽器）。
