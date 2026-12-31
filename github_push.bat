@echo off
title Discord Bot GitHub Push Tool
color 0a

echo ==========================================
echo      Discord Bot GitHub Push Tool
echo ==========================================
echo.

:: Git kontrol
git --version >nul 2>&1
if %errorlevel% neq 0 (
    echo [HATA] Git kurulu degil!
    echo https://git-scm.com/download/win
    pause
    exit
)

:: Git credential manager aktif et
git config --global credential.helper manager

:: .gitignore yoksa oluþtur
if not exist ".gitignore" (
    echo [.gitignore] olusturuluyor...

    (
        echo node_modules/
        echo .env
        echo config.json
        echo token.txt
        echo __pycache__/
        echo *.log
        echo dist/
        echo build/
        echo .DS_Store
        echo Thumbs.db
    ) > .gitignore

    echo [.gitignore] hazirlandi.
)

:: Ýlk kurulum
if not exist ".git" (

    echo.
    echo Ilk kurulum baslatiliyor...
    echo.

    set /p REPO_URL=GitHub Repo URL Gir: 

    git init
    git branch -M main
    git remote add origin %REPO_URL%

    echo.
    echo Repo baglandi.
)

echo.
set /p COMMIT_MSG=Commit Mesaji Gir: 

echo.
echo Dosyalar ekleniyor...
git add .

echo.
echo Commit olusturuluyor...
git commit -m "%COMMIT_MSG%"

echo.
echo GitHub'a pushlaniyor...
echo.

git push -u origin main --force

echo.
echo ==========================================
echo              TAMAMLANDI
echo ==========================================
echo.

pause
```
