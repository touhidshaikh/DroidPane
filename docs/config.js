// The only file you need to edit.
const SITE = {
  // "owner/repository" on GitHub. Leave empty on GitHub Pages: it is worked out from the web address.
  repo: "touhidshaikh/DroidPane",
  // Google Play link of the app, once it is published. Empty: the site says "coming soon".
  playUrl: "https://play.google.com/store/apps/details?id=com.touhidshaikh.droidpane",
  // Google Play and data protection law want a name and a way to reach you.
  publisher: "Touhid Shaikh",
  email: "touhidshaikh22@gmail.com",
  // Set to true when ads are switched on in the Android app. The privacy policy then explains them.
  ads: true,
  // false until the app is public on Google Play: the site then invites testers instead of linking to a store
  // page that only testers can open. Set it to true on launch day, and tester.enabled to false.
  released: false,
  // The invitation to test. group: your Google Group (empty for an open test). join: Play Console > Testing >
  // Closed testing > Testers > "Join on the web". popup: the small card that each visitor sees once.
  tester: {
    enabled: true,
    popup: true,
    group: "https://groups.google.com/g/tms-application-testers",
    join: "https://play.google.com/apps/testing/com.touhidshaikh.droidpane",
  },
  // Google Analytics ID such as "G-AB12CD34EF". Empty: no analytics, and visitors are not asked.
  ga: "G-0N33FHZNZH",
  // The short film on the start page. Empty: no film.
  video: "img/film.mp4",
};
