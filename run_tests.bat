@echo off
cd /d "%~dp0"
set CMS_TEST_DB=1
python -m unittest discover -s tests -v
pause
