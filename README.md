# G+ Instagram Downloader

A Windows desktop app for downloading accessible Instagram media and managing your saved posts and follow lists. Built with [Instaloader](https://github.com/instaloader/instaloader) and CustomTkinter.

![G+ Instagram Downloader app preview with sample stories](docs/app-preview.png)

## Features

- Download posts, reels, stories, highlights and profile pictures.
- Browse media thumbnails and select individual items or Shift-click a range.
- Organize downloads by account and media type, with posts grouped by upload date and highlights by name.
- Browse stories from the top of the app. Gray rings indicate viewed stories and red rings indicate downloads.
- Manage saved posts, export JSON, CSV or Excel, and import links from JSON or CSV.
- Copy selected bookmarks to other saved accounts, with optional removal after verification.
- Preview post videos in the app, assign destinations, follow the author from a selected destination, or remove bookmarks.
- Review followers, following and detected unfollowers with profile pictures. Move selected follows between saved accounts.
- Switch between light and dark modes and track download progress.

## Getting started

### Windows

Open `G+ Instagram Downloader.exe` if you have a packaged build. To build it from source, see [Development](#development).

### Download media

1. Enter a profile name or Instagram URL on the **Download** tab.
2. Choose a media type and output folder.
3. Use **View / select photos** to select items if desired. Shift-click selects a range.
4. Adjust options and select **Start Download**.

Posts and highlights are organized into folders. A post with multiple photos or videos downloads as an album. The Options tab includes metadata, filename and filtering settings.

## Accounts

The **Account** tab offers three authentication modes.

| Mode | Use |
| --- | --- |
| Anon | Access available public content without signing in. |
| Session | Use a saved Instaloader session. |
| Browser | Import cookies from a browser where you are signed in. |

Stories, highlights, saved posts and private content require an authorized session. Use **Login / Test Session** or save your own session ID with the **Cookie** controls. The **Guide** button explains how to find it. Treat session IDs and session files like passwords.

The story tray appears above the main tabs when signed in. Select a circle to preview or download a story. Instagram may record story access. Ring colors also reflect the app's local preview and download state.

## Manage saved posts

Open **Account → Manage saved**. The gallery loads available pages automatically.

- Select posts individually, Shift-click a range, or select all.
- Download selected posts or all saved posts.
- Remove bookmarks after confirming. This leaves the original Instagram posts intact.
- Export all saved posts to JSON, CSV or Excel. Excel includes preview images. Keep the image folder beside an exported JSON file.
- Import Instagram links from JSON or CSV and review the selection before saving.
- Select **Refresh** to reload the list.

Exports include available links, usernames, names and upload dates. Instagram may not provide the date a post was saved.

### Copy bookmarks between accounts

1. Save sessions for the source and destination accounts under **Account**.
2. Open **Manage saved** for the source account, select posts and choose **Copy to accounts**.
3. Assign posts to a destination using the group controls or the post preview. In the preview, use **Previous post** and **Confirm and Next** to navigate.
4. Select **Copy saved posts**. Unassigned posts are skipped.

The preview supports inline video playback through the installed VLC runtime. Click the video thumbnail to play it. **Remove from selection** only removes the item from the copy list. **Delete from Saved** removes the source bookmark after confirmation.

Optionally enable **Remove from original after verification** in the copy list. The app removes an original only after verifying its destination bookmark. Destination accounts need access to the post. Large copies can take time because Instagram requests and verification are required.

## Followers and following

Open **Account → Unfollowers** and choose a saved account.

- **Unfollowers** compares the current follower list with a local snapshot. The first successful scan establishes a baseline. Earlier unfollows cannot be recovered.
- **Followers** shows current followers and marks mutuals. **Select mutual** selects people you also follow.
- **Following** shows accounts you follow.

In Followers or Following, select users and choose **Unfollow selected** or **Move selected**. To move, choose another saved account. The app follows from the destination first and unfollows from the source only when the destination is confirmed following. Pending private-account requests leave the source unchanged. **Follow selected** can also follow users from a different saved account.

Small profile pictures load progressively. If a picture is unavailable, the app shows an initial. You can stop picture downloads to use the list sooner.

Follower snapshots are stored locally under `~/.instaloader_desktop/followers`. A missing follower can also reflect a deactivated account or another change, so review the list before acting.

## Development

Create and activate a Python virtual environment, then install the dependencies.

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

Run the tests and build the Windows executable.

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pip install pyinstaller
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm "G+ Instagram Downloader.spec"
```

The executable is written to `dist`. Inline video playback requires VLC for Windows matching the app's architecture.

## Notes

Use the app only with accounts and media you are authorized to access. Instagram may restrict requests or require a fresh session. Some features depend on Instagram's private mobile endpoints and can change as Instagram updates its service.
