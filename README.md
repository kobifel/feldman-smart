# Feldman Smart for Home Assistant

Feldman Smart is an Android app from Feldman Systems for controlling and configuring a smart home. This integration stores app settings, device presentation and control approvals in Home Assistant and exposes them through its authenticated WebSocket API.

The Android app is currently in private beta. Contact [Feldman Systems](https://www.feldman-systems.co.il/) for beta availability. This repository distributes the Home Assistant integration.

## Installation

Requires Home Assistant Core 2026.11.3 or later.

1. In HACS or Marketplace, search for **Feldman Smart** and download the integration. While the [HACS catalog submission](https://github.com/hacs/default/pull/15453) is pending, add [kobifel/feldman-smart](https://github.com/kobifel/feldman-smart) as a custom repository of type **Integration**, then select it.
2. Restart Home Assistant to load the files.
3. Open **Settings → Devices & services → Add integration**, select **Feldman Smart**, and finish setup in the UI.
4. In the Android app, configure a connection to the same Home Assistant instance. The app uses the Home Assistant account's permissions. Use a Home Assistant administrator account for installer settings and control approvals.

For updates, keep the existing integration entry to preserve stored settings and approvals.

## Zigbee emergency buttons

This optional feature requires Home Assistant's MQTT integration connected to a broker and a Zigbee button exposed as an MQTT device trigger, for example through Zigbee2MQTT. Configure the discovered button and trigger in the app.

The integration exposes administrator-only commands `feldman_smart/v1/emergency/get` and `feldman_smart/v1/emergency/set`. It subscribes to the configured MQTT trigger topics and publishes the `feldman_smart_emergency_press` Home Assistant event for the app to handle. Emergency calling, SMS and siren are handled by the Android app according to its configuration and permissions. Verify setup in Test mode first.

Discovery and monitoring read Home Assistant MQTT's internal `hass.data[DATA_MQTT].device_triggers` registry. This is a private implementation detail and a Home Assistant MQTT update can break trigger discovery or monitoring. MQTT is required for this feature only. Holyiot BLE buttons connect directly to Android and do not use it.

## API של הגדרות בגרסה 0.2.0

הפקודות משתמשות ב־`/api/websocket` של Home Assistant ובאימות המובנה שלו. בקריאה ובכתיבה נדרשת הרשאת מנהל. בחיבור שאינו לכתובת לולאה יש להשתמש ב־`wss://` עם אימות תעודה. אפשר לשדרג מרשומת ההגדרה הקיימת של 0.1.0 ולשמור את אותו קובץ אחסון.

- `feldman_smart/v1/settings/get` מחזירה `settings` ו־`revision`. האובייקט הראשוני ריק.
- `feldman_smart/v1/settings/set` מקבלת את `revision` שנקראה ואת אובייקט `settings` המלא. שדות אופציונליים: `language` עם `he` או `en`, ו־`theme` עם `system`, `light` או `dark`. אובייקט ריק מאפס את ההעדפות. שדות אחרים נדחים.
- שמירה מחזירה אישור אחרי כתיבה אטומית. השרת מחזיר `conflict` כאשר תמונת המצב השתנתה מאז הקריאה. במקרה כזה יש לקרוא שוב לפני שמירה נוספת.

## אישורי שליטה בגרסה 0.3.0

פקודות `feldman_smart/v1/approvals/get` ו־`feldman_smart/v1/approvals/set` זמינות לחשבון מנהל דרך אותו WebSocket. רשימת מזהי הישויות נשמרת באחסון נפרד מהגדרות השפה והתצוגה. הבקשה לשמירה כוללת `ids` ו־`revision`. רשימה ריקה היא ביטול מפורש של כל האישורים. לפני האתחול הראשון של הרשימה, הקריאה מחזירה `ids: null` והאפליקציה מעבירה את האישורים המקומיים בעת פעולת השמירה הראשונה. לאחר כתיבה מוצלחת, לקוחות מנהל עם חיבור פתוח מקבלים הודעה לקרוא מחדש את הרשימה. פעולות אלו עוסקות באישורי האפליקציה בלבד.

## עריכת תצוגת אביזרים בגרסה 0.4.0

פקודות `feldman_smart/v1/display/get` ו־`feldman_smart/v1/display/set` זמינות לחשבון מנהל. עריכת שם, קטגוריה, אייקון והסתרה נשמרת לפי מזהה יציב של מכשיר או ישות. השמירה דורשת `revision` ומאושרת לאחר כתיבה. האחסון נפרד מהעדפות השפה ומאישורי השליטה. יש לשמור את רשומת ההגדרה הקיימת בעת שדרוג.

## קטגוריות מותאמות בגרסה 0.5.0

ה־API לתצוגה כולל קטגוריות מותאמות וסדר קטגוריות. מנהל יכול לשנות את הקטלוג ושיוכי התצוגה. לקוחות מאומתים קוראים את הקטלוג ואת הגדרות התצוגה של הישויות שהחשבון רשאי לקרוא ב־Home Assistant. מחיקת קטגוריה מסירה רק את שיוך התצוגה המותאם, ומחזירה את האביזרים לקטגוריה הרגילה. API ההעדפות ואישורי השליטה נשארים תואמים.

## ספריית אייקונים בגרסה 0.6.0

קטגוריה יכולה לשמור מזהה Material Icons בשדה `icon_id` בנוסף לשדה `icon` הקיים, המשמש גיבוי ללקוחות ישנים. השרת מחזיר `icon_library: true` ומאפשר איפוס בחירה באמצעות מחרוזת ריקה. לקוח ישן ששומר קטגוריה עם אותו אייקון גיבוי משמר את המזהה המורחב.

## License

The [MIT license](LICENSE) applies only to the Feldman Smart Home Assistant integration source code and its associated documentation. The Feldman Smart Android app, logos, icons, and other branding assets, including the contents of `custom_components/feldman_smart/brand/`, are expressly excluded. Copyright © 2026 Kobi Nisan Feldman. All rights reserved for the excluded materials.

### Integration branding

The `custom_components/feldman_smart/brand/` directory contains the text-free icon and the full wordmark at standard and high-density sizes. Both use the original dark badge treatment, which retains contrast in light and dark themes through Home Assistant's standard brand fallback.

Home Assistant 2026.3 and later can serve these files directly from the installed integration. The integration's declared minimum version is 2026.11.3, which includes Marketplace. Older standalone HACS versions may show a placeholder in their catalogue even when the installed integration shows its icon in Home Assistant. The Marketplace catalogue can use brand assets packaged with a published release.

## פעולות בגרסה 0.8.0

ה־API הקיים של התצוגה מחזיר אובייקט `actions` עם העדפות עבור ישויות `script.*`. כתיבה דורשת חשבון מנהל ומספר Revision תקף. משתמשים אחרים מקבלים רק פעולות גלויות ומאושרות שיש להם הרשאת קריאה עבורן. גרסאות קודמות של האפליקציה יכולות להמשיך לשמור הגדרות תצוגה בלי לדרוס את הגדרות הפעולות. הגדרות אלה אינן משנות את תוכן הסקריפטים ב־Home Assistant.
