/**
 * Google Apps Script Web App for SS-Video Clipper User Registration & Notifications.
 *
 * Setup (takes 2 minutes, 100% free):
 * 1. Go to https://sheets.new to create a new Google Sheet (e.g. "SS-Video Clipper Users").
 * 2. Click Extensions -> Apps Script.
 * 3. Paste this entire code and click Save.
 * 4. Click Deploy -> New deployment -> Select type: "Web app".
 *    - Execute as: "Me"
 *    - Who has access: "Anyone"
 * 5. Authorize permissions when prompted, then copy the Web App URL (ends with /exec).
 */

function doPost(e) {
  try {
    var data = JSON.parse(e.postData.contents || "{}");
    var name = String(data.name || "Unknown").trim();
    var email = String(data.email || "Not provided").trim();
    var platform = String(data.platform || "Unknown").trim();
    var version = String(data.version || "").trim();
    var rating = String(data.rating || "5").trim();
    var comment = String(data.comment || "").trim();
    var starred = data.starred_clicked ? "Yes" : "No";
    var timestamp = new Date();

    // 1. Log user to the active Google Sheet
    var sheet = SpreadsheetApp.getActiveSpreadsheet().getActiveSheet();
    if (sheet.getLastRow() === 0) {
      sheet.appendRow([
        "Timestamp",
        "Name",
        "Email",
        "Platform",
        "Version",
        "Rating",
        "Comment",
        "GitHub Star Clicked"
      ]);
    }
    sheet.appendRow([
      timestamp,
      name,
      email,
      platform,
      version,
      rating,
      comment,
      starred
    ]);

    // 2. Send email notification to your Gmail
    var ownerEmail = Session.getEffectiveUser().getEmail();
    var subject = "[SS-Video Clipper] New User: " + name + " (" + platform + ")";
    var body =
      "A new user registered in SS-Video Clipper:\n\n" +
      "Name: " + name + "\n" +
      "Email: " + email + "\n" +
      "Platform: " + platform + "\n" +
      "App Version: " + version + "\n" +
      "Rating: " + rating + "/5\n" +
      "GitHub Star Clicked: " + starred + "\n" +
      "Comment: " + (comment || "(none)") + "\n" +
      "Time: " + timestamp.toString() + "\n";

    MailApp.sendEmail(ownerEmail, subject, body);

    return ContentService.createTextOutput(
      JSON.stringify({ ok: true, message: "Welcome! Access unlocked." })
    ).setMimeType(ContentService.MimeType.JSON);
  } catch (err) {
    return ContentService.createTextOutput(
      JSON.stringify({ ok: false, error: String(err) })
    ).setMimeType(ContentService.MimeType.JSON);
  }
}
