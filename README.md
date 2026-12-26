# HOSxP Database Monitor

โปรแกรมเดสก์ท็อปสำหรับติดตามการทำงานของฐานข้อมูล HOSxP ที่ใช้ MySQL/MariaDB แสดงรายการ process และ query ที่กำลังทำงาน พร้อมกราฟสถานะและการแจ้งเตือนผ่าน Discord

## ความสามารถ

- แสดง process จาก `information_schema.PROCESSLIST` พร้อมชื่อผู้ใช้และชื่อเครื่อง โดยเชื่อมข้อมูลกับตาราง `onlineuser` และ `opduser`
- แสดงกราฟอัตราการเขียนข้อมูล InnoDB, จำนวน active query และจำนวน connection โดยเก็บข้อมูลล่าสุดไม่เกิน 12 จุด
- รีเฟรชข้อมูลอัตโนมัติทุก 5 วินาที (ปิดหรือเปิดได้จากหน้าหลัก) หรือกด **รีเฟรชข้อมูล**
- แจ้งเตือน Discord เมื่อพบ query ที่ทำงานนานเกิน 30 วินาที และเมื่ออัตราการเขียนดิสก์ถึง 5 MB/s ขึ้นไป
- ตั้งค่า IP ที่ไม่ต้องการให้ส่งการแจ้งเตือน query ค้าง
- ส่งออกข้อมูลในตารางเป็น CSV, เรียงข้อมูลตามหัวคอลัมน์ และคัดลอกข้อมูลจากแถวหรือเซลล์
- สั่ง Kill process ที่เลือกได้ โดยโปรแกรมจะแสดงหน้าต่างให้ยืนยันก่อน
- กดปุ่มปิดหน้าต่างเพื่อย่อโปรแกรมลง system tray; เลือกเปิดหน้าต่างหรือออกจากโปรแกรมได้จากไอคอน

## ความต้องการ

- Windows
- Python ที่ติดตั้ง `tkinter` (มักมีมาพร้อม Python บน Windows)
- การเข้าถึง MySQL/MariaDB ของ HOSxP และสิทธิ์ฐานข้อมูลที่เพียงพอสำหรับอ่าน process list, สถานะเซิร์ฟเวอร์ และตาราง `onlineuser`/`opduser`
- การเชื่อมต่ออินเทอร์เน็ต หากต้องการใช้ Discord webhook

## ติดตั้งและเริ่มใช้งานจากซอร์สโค้ด

เปิด PowerShell หรือ Command Prompt ในโฟลเดอร์โปรแกรม แล้วติดตั้งไลบรารีที่ใช้:

```powershell
python -m pip install matplotlib pystray Pillow PyMySQL requests
```

จากนั้นเริ่มโปรแกรม:

```powershell
python importconfigparser.py
```

เมื่อต้องการใช้ไฟล์โปรแกรมที่สร้างไว้แล้ว ให้เปิด `dist\importconfigparser.exe` โดยวาง `config.ini` ไว้ในโฟลเดอร์เดียวกับไฟล์ `.exe`

## ตั้งค่าการเชื่อมต่อ

1. เปิดโปรแกรม แล้วเลือก **ตั้งค่า (Settings) > ตั้งค่า Database & Discord**
2. กรอก Host IP, Database Name, User, Password และ Port ของ MySQL/MariaDB (ค่าเริ่มต้นของโปรแกรมคือ `3306`)
3. กด **Test DB** เพื่อตรวจสอบการเชื่อมต่อ
4. ถ้าต้องการรับการแจ้งเตือน ให้กรอก Discord Webhook URL และกด **Test Webhook**
5. เพิ่ม IP ที่ต้องการยกเว้นการแจ้งเตือน หรือเลือก process ใน Dashboard แล้วกด **ดึงจากตาราง**
6. กด **บันทึกทั้งหมด** โปรแกรมจะบันทึกค่าไว้ใน `config.ini` และลองโหลดข้อมูลใหม่

โปรแกรมอ่านและเขียน `config.ini` ในโฟลเดอร์ทำงานปัจจุบัน (current working directory) ถ้าไม่มีไฟล์หรือยังไม่มีข้อมูลเชื่อมต่อ ให้เปิดหน้าต่างตั้งค่าและบันทึกค่าก่อน

ตัวอย่างรูปแบบไฟล์ (ใส่ค่าของระบบคุณเอง):

```ini
[Database]
host = <database-host>
dbname = <database-name>
user = <database-user>
password = <database-password>
port = 3306
webhook = <discord-webhook-url>
ignored_ips = <ip-address-1>,<ip-address-2>
```

## การใช้งานบน Dashboard

- เลือกแถวในตารางเพื่อดู process; คลิกหัวคอลัมน์เพื่อเรียงลำดับ
- คลิกขวาที่แถว แล้วเลือกคัดลอกข้อมูลทั้งแถวหรือคัดลอกค่าในเซลล์
- กด **Export CSV** แล้วเลือกตำแหน่งบันทึก
- กด **Kill Process ที่เลือก** เพื่อยุติ process หลังยืนยัน ควรใช้ด้วยความระมัดระวัง เพราะอาจทำให้คำสั่งหรือการทำงานของผู้ใช้ถูกยกเลิก
- กดปุ่ม X เพื่อซ่อนหน้าต่างลง system tray; หากต้องการปิดโปรแกรมจริง ให้เลือก **ปิดโปรแกรม (Exit)** จากเมนูไอคอน

## สร้างไฟล์ EXE

ติดตั้ง PyInstaller แล้วรันคำสั่งจากโฟลเดอร์โปรแกรม:

```powershell
python -m pip install pyinstaller
pyinstaller --noconsole --onefile importconfigparser.py
```

ไฟล์ที่สร้างจะอยู่ใน `dist\importconfigparser.exe` และต้องเตรียม `config.ini` ไว้ข้างไฟล์ EXE ก่อนเปิดใช้งาน

## ความปลอดภัย

`config.ini` อาจมีรหัสผ่านฐานข้อมูลและ Discord Webhook URL ซึ่งถือเป็นข้อมูลลับ อย่าเผยแพร่หรือ commit ไฟล์นี้ลง Git; จำกัดสิทธิ์การเข้าถึงไฟล์ และเปลี่ยนรหัสผ่านหรือ webhook ทันทีหากเผลอเปิดเผยแล้ว
