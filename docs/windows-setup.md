# Emergency Cloud Cam: Setting Up on Windows

How to clone this project on a Windows PC and continue developing it.

Legend: 👤 = you do it · 🤖 = a script does it · 🧪 = check it worked

---

## Pick your path

| Path | Use it when | You install |
|---|---|---|
| **A. App only** | The backend is already deployed in your Learner Lab and you only work on the Flutter app | Git, Flutter, Android Studio, AWS CLI |
| **B. App + backend** | You also change Lambda code or the SAM template, deploy to a **new** lab account, or run the backend tests | Everything in A **plus** WSL (Ubuntu) with SAM CLI, Python 3.14, FFmpeg |

Why WSL for the backend: the deploy and test scripts are bash scripts and use Linux tools (`curl`, `tar`, `md5sum`, `file`, FFmpeg). WSL runs them unchanged. Flutter and Android builds stay on normal Windows, where the USB phone connection works.

---

## Step 0: Before you leave the Linux PC 👤

Git only carries what is committed. These files are **git-ignored on purpose** and will **not** be in your clone:

| File | Contains | On Windows you… |
|---|---|---|
| `.aws/credentials`, `.aws/config` | Lab credentials (expire every session anyway) | Create them again (Step A6) |
| `backend/deploy.env` | Your alarm email | Copy from `backend/deploy.env.example` (Step B4) |
| `lib/config/aws_config.dart` | API URL + Cognito IDs | Generate it (Step A7 or B5). **The app does not compile without it.** |
| `backend/layers/ffmpeg/bin/ffmpeg` | 49 MB FFmpeg binary | Downloaded automatically by `deploy.sh` |
| `backend/.venv/`, `build/`, `.aws-sam/` | Build output | Recreated automatically |

- [ ] Commit and push everything: `git add -A && git commit -m "…" && git push`
- [ ] Check on GitHub that `backend/`, `lib/`, `docs/` and `.gitattributes` are there

---

## Path A: App only

### A1. Git
- [ ] Install **Git for Windows** from https://git-scm.com/download/win (default options are fine)
- [ ] In PowerShell, allow long file paths (Flutter/Gradle paths get long):
  ```powershell
  git config --global core.longpaths true
  ```

### A2. Clone the project
- [ ] Clone into a **short path, outside OneDrive** (OneDrive sync locks build files):
  ```powershell
  mkdir C:\dev
  cd C:\dev
  git clone https://github.com/Antithesis0012/Emergency-cloud-cam emergency_cloud_cam
  ```
- `.gitattributes` keeps shell scripts in Linux (LF) line endings, so they still work in WSL later.

### A3. Flutter SDK
- [ ] Download the Flutter SDK zip for Windows (stable) from https://docs.flutter.dev/get-started/install/windows and extract it to `C:\dev\flutter`
  - The project was built with **Flutter 3.38.8 / Dart 3.10.7**. Use that version or newer.
- [ ] Add `C:\dev\flutter\bin` to your user **PATH** (Start → "Edit environment variables for your account" → Path → New)
- [ ] **Turn on Windows Developer Mode** (Settings → System → For developers → Developer Mode). Flutter needs it for plugin symlinks; without it the build fails with *"Building with plugins requires symlink support"*.
- [ ] Open a **new** terminal: `flutter --version`

### A4. Android Studio + SDK
- [ ] Install **Android Studio** from https://developer.android.com/studio
- [ ] First launch → Standard setup (installs the Android SDK)
- [ ] Settings → Languages & Frameworks → Android SDK → **SDK Tools** tab → tick **Android SDK Command-line Tools** → Apply
- [ ] Accept the licenses: `flutter doctor --android-licenses` (answer `y` to all)
- [ ] 🧪 `flutter doctor`: **Flutter** and **Android toolchain** both show ✓ (Visual Studio is only for Windows desktop apps, so you can ignore it)

### A5. Phone connection
- [ ] On the phone: Settings → About phone → tap **Build number** 7× → Developer options → **USB debugging** on
- [ ] Connect by USB and accept *"Allow USB debugging?"*
- [ ] If the phone doesn't show up: install the **Google USB Driver** (Android Studio → SDK Manager → SDK Tools), or your phone maker's USB driver
- [ ] 🧪 `flutter devices` lists the phone

### A6. AWS CLI + lab credentials
- [ ] Install **AWS CLI v2** (MSI) from https://aws.amazon.com/cli/ → open a new terminal → `aws --version`
- [ ] Create the folder `.aws` in the project root with two files:

  `C:\dev\emergency_cloud_cam\.aws\config`
  ```ini
  [default]
  region = us-east-1
  output = json
  ```
  `C:\dev\emergency_cloud_cam\.aws\credentials`: paste the block from **Learner Lab → Start Lab → AWS Details → AWS CLI: Show**
  ```ini
  [default]
  aws_access_key_id=...
  aws_secret_access_key=...
  aws_session_token=...
  ```
- [ ] Open the project folder in **VS Code**, then open a **new terminal** (`.vscode/settings.json` points VS Code's PowerShell terminals at these files)
- [ ] 🧪 `aws sts get-caller-identity` shows an ARN with `voclabs`
- Outside VS Code, set the paths yourself first:
  ```powershell
  $env:AWS_SHARED_CREDENTIALS_FILE = "$PWD\.aws\credentials"; $env:AWS_CONFIG_FILE = "$PWD\.aws\config"
  ```

### A7. Generate the app config 🤖
Reads the deployed stack's outputs and writes `lib\config\aws_config.dart`:
```powershell
powershell -ExecutionPolicy Bypass -File backend\scripts\write_flutter_config.ps1
```
- [ ] 🧪 `lib\config\aws_config.dart` exists and has 4 non-empty values
- Error *"Stack 'ecc' not found"*: this lab account has no backend yet, so follow Path B.

### A8. Run the app
- [ ] `flutter pub get`
- [ ] `flutter run` (first Android build takes ~10 min; later ones are fast)
- [ ] 🧪 The app opens on the Cognito sign-in screen. Existing accounts work if it's the same lab account.

---

## Path B: App + backend (WSL)

Do Path A first (at least A1–A6).

### B1. Install WSL with Ubuntu
- [ ] PowerShell **as Administrator**:
  ```powershell
  wsl --install -d Ubuntu-24.04
  ```
- [ ] Restart if asked, open **Ubuntu** from the Start menu, and create a Linux username + password
- [ ] VS Code: install the **WSL** extension. Then `wsl` in a terminal gives you a Linux shell.

### B2. Linux tools inside WSL
Run in the **Ubuntu** terminal:
- [ ] Base tools + FFmpeg (used by the backend tests and the smoke test):
  ```bash
  sudo apt update && sudo apt install -y unzip curl file ffmpeg software-properties-common
  ```
- [ ] **Python 3.14** (matches the Lambda runtime; `sam build` needs the same version):
  ```bash
  sudo add-apt-repository -y ppa:deadsnakes/ppa
  sudo apt install -y python3.14 python3.14-venv
  ```
- [ ] **AWS CLI v2** (Linux):
  ```bash
  cd /tmp && curl -LO https://awscli.amazonaws.com/awscli-exe-linux-x86_64.zip
  unzip -q awscli-exe-linux-x86_64.zip && sudo ./aws/install && rm -rf aws awscli-exe-linux-x86_64.zip
  ```
- [ ] **AWS SAM CLI** (Linux):
  ```bash
  cd /tmp && curl -LO https://github.com/aws/aws-sam-cli/releases/latest/download/aws-sam-cli-linux-x86_64.zip
  unzip -q aws-sam-cli-linux-x86_64.zip -d sam-installation && sudo ./sam-installation/install
  rm -rf sam-installation aws-sam-cli-linux-x86_64.zip
  ```
- [ ] 🧪 `python3.14 --version`, `aws --version`, `sam --version`, `ffmpeg -version`

### B3. Open the project from WSL
Your Windows drive is at `/mnt/c`, so WSL works on the **same files** (one clone, one `.aws/credentials`):
```bash
cd /mnt/c/dev/emergency_cloud_cam
```
- [ ] 🧪 `ls backend/scripts` shows `deploy.sh`, `smoke_test.sh`, …
- The scripts read credentials from the project's `.aws/` folder themselves. No extra setup.

### B4. Deployment settings
- [ ] `cp backend/deploy.env.example backend/deploy.env`
- [ ] Edit `backend/deploy.env` and set `OPS_EMAIL=you@example.com`

### B5. Deploy 🤖
```bash
bash backend/scripts/deploy.sh
```
It checks credentials → downloads FFmpeg (slow mirror, a few minutes the first time) → `sam build` → `sam deploy` → writes `lib/config/aws_config.dart`.
- [ ] First deploy in a new lab account: click **Confirm subscription** in the AWS email sent to `OPS_EMAIL`
- [ ] 🧪 Ends with `Successfully created/updated stack - ecc`

### B6. Live smoke test 🧪
```bash
bash backend/scripts/smoke_test.sh
```
- [ ] Ends with `SMOKE TEST PASSED` (creates a test user, uploads 2 chunks, merges, deletes the recording through the API, cleans up)

### B7. Backend unit tests (optional)
```bash
cd backend
python3.14 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
cd tests && ../.venv/bin/python -m unittest test_video test_flow
```
- [ ] 🧪 `Ran 25 tests … OK`

---

## Every lab session 👤

- [ ] Learner Lab → **Start Lab** → AWS Details → AWS CLI: Show → paste into `.aws\credentials` (the same file is used by PowerShell and WSL)
- [ ] 🧪 `aws sts get-caller-identity`
- The app itself doesn't need fresh credentials (phones sign in with Cognito), **but the lab must be running**: after *End Lab* the backend stops answering. Start the lab before using or demoing the app.

## Switching to a new lab account

- [ ] New credentials (above)
- [ ] Path B: `bash backend/scripts/deploy.sh` (in WSL), which also rewrites `aws_config.dart`
- [ ] `flutter run` again (the app needs the new IDs). Users sign up again; old recordings stay in the old account.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `$'\r': command not found` when running a `.sh` script | The file got Windows line endings. Run `git config --global core.autocrlf input`, then `git rm --cached -r . && git reset --hard` (only with no uncommitted changes!) |
| *"Building with plugins requires symlink support"* | Turn on Windows **Developer Mode** (A3) |
| `Target of URI doesn't exist: 'aws_config.dart'` | Generate it (A7 or B5) |
| `ExpiredToken` / `InvalidClientTokenId` | Lab session ended: paste fresh credentials |
| PowerShell: *"running scripts is disabled on this system"* | Use the `powershell -ExecutionPolicy Bypass -File …` form shown in A7 |
| `flutter devices` doesn't show the phone | USB debugging on, accept the prompt, try another cable/port, install the USB driver (A5) |
| Gradle build very slow / file locked | Project inside OneDrive or antivirus scanning: move it to `C:\dev`, or exclude the folder from real-time scanning |
| `sam build` says Python 3.14 not found | Install it in **WSL** (B2), not on Windows |
| iOS build | Not possible on Windows: iOS builds need a Mac with Xcode |

---

## Note
`write_flutter_config.ps1` has not been run on Windows yet (it was written on Linux). If it fails, run `bash backend/scripts/deploy.sh` in WSL instead. It writes the same file.
