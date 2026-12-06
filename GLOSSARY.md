# BD News Lens & BCS Editorial Studio

A bilingual Bangladesh news aggregator and BCS editorial reading studio where visitors read and annotate locally while members sync private study progress and admins curate shared feeds.

## Language

### Roles

**Visitor**:
An unauthenticated person browsing news, reading Shared Editorials, and keeping local Study State and Annotations in the browser.
_Avoid_: guest, anonymous user, unlogged-in user

**Member**:
A signed-in reader with a Profile, synced private Study State and Annotations, and private Personal Editorials.
_Avoid_: user, account, subscriber

**Admin**:
A Member authorized to trigger ingestion and AI grading, curate Shared Editorials, inspect portal health, and manage Member access.
_Avoid_: owner, moderator, superuser

**Profile**:
A Member's display name, optional bio, and optional target exam or study focus.
_Avoid_: user settings, account details

### Content & Study Artifacts

**Shared Editorial**:
A scraped or Admin-published editorial visible to all Visitors and Members and eligible for AI grading.
_Avoid_: public article, global editorial

**Personal Editorial**:
A manually added or URL-imported editorial visible, editable, and deletable only by its creating Member, graded heuristically.
_Avoid_: private article, custom editorial

**Study State**:
A reader's private read and bookmark markers on an editorial.
_Avoid_: article flags, reading progress

**Annotation**:
A reader's private paragraph-anchored quote highlight and optional study note on an editorial.
_Avoid_: highlight, note, bookmark
