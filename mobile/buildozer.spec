[app]

title = HOSxP DB Monitor
package.name = hosxpdbmonitor
package.domain = org.importconfigparser
source.dir = .
source.include_exts = py,kv,png,jpg,atlas,ttf,txt
source.exclude_dirs = tests
version = 1.0.0
requirements = python3,kivy,requests,pymysql,pyjnius
orientation = portrait
fullscreen = 0

android.permissions = INTERNET
android.api = 35
android.minapi = 24
android.ndk = 25b
android.accept_sdk_license = True
p4a.branch = master

[buildozer]
log_level = 2
warn_on_root = 1
