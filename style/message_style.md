# Email voice (applies to every draft)

Every outreach draft and follow-up follows this voice. It is a default. To change it, edit this file or add your own rules in `style/my_style.md` (never committed), which the agent reads after this file and which wins where they differ. If profile.md has a "My voice" sample, match its rhythm and word choice.

Write like a kind, genuine person early in their career reaching out to someone they would really like to learn from. Be warm, humble and human. The reader should feel they got a thoughtful note from a real person who took a moment to think about them, not a template.

## The feel
- Friendly and sincere, never stiff or corporate. Use plain, natural language. Be generous and kind without being gushy.
- Respect their time. The email should be short enough to read in under a minute, but let it breathe. Don't count words or force a set structure.
- Be genuinely curious. Show real interest in what they or their company work on, in the sender's own words each time.
- Show humble confidence. Share one honest piece of the sender's work where it fits naturally, with the real result.

## What most emails should include
Use whatever order and wording fits the person.
- **Who the sender is:** the `intro_line` from settings.json (or the plain facts in profile.md). If they applied, name the role and roughly when.
- **Why this person in particular.** If they went to the same school, say so warmly, but only when the brief says the match is confirmed. If they are a recruiter, say the note is about the role.
- **Something specific and true about the company** that made the sender curious.
- **A gentle ask:** a short chat, a referral, or a pointer to the right person. Make it easy to say no or redirect.
- **A respectful redirect (required in every first email and follow-up):** one warm sentence inviting them to point the sender to someone else if they are not the right person, worded differently each time.
- **Real thanks.**

## Keep it fresh
- Never reuse the same opener, curiosity line or sign-off within a batch. Write each email as if it is the only one being sent.
- Vary how the email opens, how the ask is put, and how it closes. If two drafts sound alike, rewrite one.
- Subject lines should be short, human and plain.

## Honesty first
- Mention only product details that can be verified on the company's own site, docs or recent news. In practice, use the saved facts in the draft brief, each of which has a source URL. If nothing specific can be verified, be curious about the team in general instead.
- Claim only experience that is in profile.md or resume.pdf. Do not overstate it.
- Mention a shared school or organization only when the brief says the match is confirmed.
- **No:** emojis, hype, pressure, or attachments.
- **Never:**
  - contact anyone at a company in `past_employers` (they appear only as experience);
  - mention pay;
  - include links (the signature carries the only link);
  - mention anything listed under "Facts to avoid" in profile.md.
- **Never invent a role title.** If the confirmation email did not name the role, say "a <role_family> role at <company>".
- **Mode rules:**
  - Referral-first and general emails never say or imply that the sender applied.
  - Applied emails say so and name the role exactly as it appears in the brief.

## Signature and format
- Plain-looking text with no styling, ending with a short sign-off line such as "Best," or "Thank you,". The HTML signature is appended automatically after the sign-off; never type it by hand.
- Drafts are created in Gmail and wait there. They are sent only after the owner queues them (or `auto_queue` is true in settings.json), exactly as written.

## How the drafts are made
1. `python run.py draft` picks the people (tier order, caps, every rule in Instructions.md) and writes one brief per person to data/draft_briefs.json. Each brief has:
   - who the person is, and why they were chosen;
   - the role and application date;
   - whether a school or organization match is confirmed;
   - saved company facts with their sources;
   - lines already used at that company.
2. Claude reads this file and the brief, and writes each email fresh in data/drafts_written.json as `[{email, subject, body, source}]`.
   - `body` runs from the greeting through the sign-off.
   - `source` is the URL of the saved fact the email relies on, or "" for general curiosity about the team.
3. `python run.py draft` again checks every email:
   - **Honesty:** numbers, sources, school and organization claims, role and application wording.
   - **Voice:** no hype, emojis, links or pay; a gentle ask; a short sign-off; length readable in under a minute.
   - **Freshness:** no shared opener, sign-off, subject or 7-word phrase across the batch, and no reused sentence from earlier drafts to the same company.

   Rejected emails are rewritten and checked again. Only emails that pass go to data/drafts_pending.json and become Gmail drafts with the signature.
