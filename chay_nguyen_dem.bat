@echo off
chcp 65001 >nul
cd /d "C:\Users\HP\Desktop\Traduction\Github\webdockinhtruyenthong-audio"
echo ========================================================================
echo   SINH AM THANH GIONG HOAI MY (CHAY NGUYEN DEM - KHONG TON TOKEN AI)
echo   - Nghi 3 giay giua moi tep de khong bi may chu Microsoft chan IP
echo   - Tu dong cap nhat manifest.json va push len GitHub moi 50 tep
echo   - Bam Ctrl+C bat ky luc nao de dung an toan (lan sau chay tiep)
echo ========================================================================
python -u generate_audio.py --wave all --concurrency 1 --delay 3 --chunk-chars 220 --passes 6 --pass-wait 600 --push-every 50
echo.
echo Da chay xong hoac tam dung! Nhan phim bat ky de dong cua so.
pause
