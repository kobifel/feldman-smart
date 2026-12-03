# Feldman Smart ל־Home Assistant

אינטגרציה מקומית בתצורת שלד. יעד הפיתוח הראשוני הוא Home Assistant Core 2026.11.3. גרסה זו דורשת Python 3.14.2 ומעלה. Python 3.13 מתאים לבדיקת תחביר ו־JSON מקומית בלבד.

## התקנה עתידית במערכת ניסוי

1. העתק את `custom_components/feldman_smart` לתוך `custom_components` בתיקיית ההגדרות של מערכת הניסוי.
2. הפעל מחדש את Home Assistant של מערכת הניסוי כדי לטעון את קובצי האינטגרציה.
3. פתח Settings → Devices & services → Add integration, בחר **Feldman Smart** ואשר את ההגדרה. אין צורך בהגדרת YAML.

## API של הגדרות בגרסה 0.2.0

הפקודות משתמשות ב־`/api/websocket` של Home Assistant ובאימות המובנה שלו. בקריאה ובכתיבה נדרשת הרשאת מנהל. בחיבור שאינו לכתובת לולאה יש להשתמש ב־`wss://` עם אימות תעודה. אפשר לשדרג מרשומת ההגדרה הקיימת של 0.1.0 ולשמור את אותו קובץ אחסון.

- `feldman_smart/v1/settings/get` מחזירה `settings` ו־`revision`. האובייקט הראשוני ריק.
- `feldman_smart/v1/settings/set` מקבלת את `revision` שנקראה ואת אובייקט `settings` המלא. שדות אופציונליים: `language` עם `he` או `en`, ו־`theme` עם `system`, `light` או `dark`. אובייקט ריק מאפס את ההעדפות. שדות אחרים נדחים.
- שמירה מחזירה אישור אחרי כתיבה אטומית. השרת מחזיר `conflict` כאשר תמונת המצב השתנתה מאז הקריאה. במקרה כזה יש לקרוא שוב לפני שמירה נוספת.

## בדיקת קבלה במעבדה

1. התקן 0.2.0 במעבדה והפעל מחדש את Home Assistant. השאר את רשומת ההגדרה הקיימת.
2. התחבר כמנהל ובצע קריאה. שמור את תמונת המצב המקורית. כתוב העדפות ניסוי ובצע קריאה נוספת. השווה את ההעדפות ואת ה־`revision` לערכים שהתקבלו באישור הכתיבה.
3. שלח גרסה קודמת של `revision` וודא שמתקבל `conflict`. בדוק ששדה שאינו מוכר נדחה ושחשבון רגיל מקבל שגיאת הרשאה בקריאה ובכתיבה.
4. הפעל מחדש את Home Assistant במעבדה, התחבר מחדש וקרא את ההגדרות. ודא שההעדפות וה־`revision` זהים לאלו שהתקבלו לפני האתחול. שחזר את ההעדפות המקוריות באמצעות ה־`revision` העדכני.

## אישורי שליטה בגרסה 0.3.0

פקודות `feldman_smart/v1/approvals/get` ו־`feldman_smart/v1/approvals/set` זמינות לחשבון מנהל דרך אותו WebSocket. רשימת מזהי הישויות נשמרת באחסון נפרד מהגדרות השפה והתצוגה. הבקשה לשמירה כוללת `ids` ו־`revision`. רשימה ריקה היא ביטול מפורש של כל האישורים. לפני האתחול הראשון של הרשימה, הקריאה מחזירה `ids: null` והאפליקציה מעבירה את האישורים המקומיים בעת פעולת השמירה הראשונה. לאחר כתיבה מוצלחת, לקוחות מנהל עם חיבור פתוח מקבלים הודעה לקרוא מחדש את הרשימה. פעולות אלו עוסקות באישורי האפליקציה בלבד.

## עריכת תצוגת אביזרים בגרסה 0.4.0

פקודות `feldman_smart/v1/display/get` ו־`feldman_smart/v1/display/set` זמינות לחשבון מנהל. עריכת שם, קטגוריה, אייקון והסתרה נשמרת לפי מזהה יציב של מכשיר או ישות. השמירה דורשת `revision` ומאושרת לאחר כתיבה. האחסון נפרד מהעדפות השפה ומאישורי השליטה. יש לשמור את רשומת ההגדרה הקיימת בעת שדרוג.

## קטגוריות מותאמות בגרסה 0.5.0

ה־API לתצוגה כולל קטגוריות מותאמות וסדר קטגוריות. מנהל יכול לשנות את הקטלוג ושיוכי התצוגה. לקוחות מאומתים קוראים את הקטלוג ואת הגדרות התצוגה של הישויות שהחשבון רשאי לקרוא ב־Home Assistant. מחיקת קטגוריה מסירה רק את שיוך התצוגה המותאם, ומחזירה את האביזרים לקטגוריה הרגילה. API ההעדפות ואישורי השליטה נשארים תואמים.

## ספריית אייקונים בגרסה 0.6.0

קטגוריה יכולה לשמור מזהה Material Icons בשדה `icon_id` בנוסף לשדה `icon` הקיים, המשמש גיבוי ללקוחות ישנים. השרת מחזיר `icon_library: true` ומאפשר איפוס בחירה באמצעות מחרוזת ריקה. לקוח ישן ששומר קטגוריה עם אותו אייקון גיבוי משמר את המזהה המורחב.

## הפצה עתידית ב־HACS

תיקייה זו בנויה כשורש מאגר הפצה עם `hacs.json` ו־`custom_components/feldman_smart`. בעת הפצה יש לייצא את תוכן התיקייה לשורש המאגר, לקבוע כתובת תיעוד ייעודית ובעלי קוד, ולבדוק גרסה מתויגת במערכת ניסוי. כתובת האתר במניפסט היא הפניה זמנית לאתר הפרויקט.

## License

The [MIT license](LICENSE) applies only to the Feldman Smart Home Assistant integration source code and its associated documentation. The Feldman Smart Android app, logos, icons, and other branding assets, including the contents of `custom_components/feldman_smart/brand/`, are expressly excluded. Copyright © 2026 Kobi Nisan Feldman. All rights reserved for the excluded materials.

### Integration branding

The `custom_components/feldman_smart/brand/` directory contains the text-free icon and the full wordmark at standard and high-density sizes. Both use the original dark badge treatment, which retains contrast in light and dark themes through Home Assistant's standard brand fallback.

Home Assistant 2026.3 and later can serve these files directly from the installed integration. The integration's declared minimum version is 2026.11.3, which includes Marketplace. Older standalone HACS versions may show a placeholder in their catalogue even when the installed integration shows its icon in Home Assistant. The Marketplace catalogue can use brand assets packaged with a published release.

## פעולות בגרסה 0.8.0

ה־API הקיים של התצוגה מחזיר אובייקט `actions` עם העדפות עבור ישויות `script.*`. כתיבה דורשת חשבון מנהל ומספר Revision תקף. משתמשים אחרים מקבלים רק פעולות גלויות ומאושרות שיש להם הרשאת קריאה עבורן. גרסאות קודמות של האפליקציה יכולות להמשיך לשמור הגדרות תצוגה בלי לדרוס את הגדרות הפעולות. הגדרות אלה אינן משנות את תוכן הסקריפטים ב־Home Assistant.
