---
name: gsk-telephony
version: 1.0.0
description: 'Phone calls and text messages on the user''s behalf, placed by Spark,
  the user''s agent in GenTeam: this agent sends Spark the task with `gsk genteam`
  and reads its result. For any errand a call to a business or person can handle (book,
  change, cancel, ask, confirm or negotiate), whether or not the task mentions a call,
  or an SMS to a phone number. Spark''s reply carries how the call went, with its
  recording, report and transcript. Not for emergency or premium-rate numbers, sensitive
  institutions, or sales, marketing and political calls.'
metadata:
  category: general
  generated_by: genspark_tool_cli/generate_skills.py
  requires:
    bins:
    - gsk
  cliHelp: gsk genteam --help
---

# gsk-telephony

**PREREQUISITE:** Read `../gsk-shared/SKILL.md` for auth, global flags, and security rules.

## This account's calls and texts are placed by Spark: three steps

This agent places no call and sends no text, and has no `gsk telephony`
command: for every account they run only inside GenTeam, by Spark, the
user's own agent in Genspark's GenTeam. A phone task is three steps: get
Spark's conversation (it is set up first when the account has none), send
Spark the request, read Spark's result.

Call or text is what the user asked for, in their own word. A request to
call, ring or phone someone is a call, also when it comes with words to
pass on — a message to leave, a greeting written out in full: those words
are what the call says and go into its purpose. A request for a written
message (an SMS, a text message) is a text. When the user has asked how
to place a call and none has been placed yet, a number that then comes
with words under a label such as "Message:" is that call — the label
names what the call says, not a text — unless the label itself names a
text ("Text message:"). In every other place — as a first message, after
talk of a text, once a call has been placed — a number with a labelled
message and no request to call is a text.

Not every message that holds a phone number or the word "call" is a phone
task. A message that is a phone number and a word or two about it (a name,
"telephone") does not say what the user wants done with it: ask, and run
no command until they have said. A question about calls the user made
or recorded on their own phone (a recording, notes of a call, a file they
uploaded) is answered from the user's files and this conversation: it is
not sent to Spark.

## Step 1: Spark's conversation

A phone task starts with `gsk genteam spark`, before any question or
search for a number. It places no call and sends no text. Its answer:

- **Spark's conversation** (`status: ok`): `channel_id` is where the
  request goes and `link` is where the user finds it. `created: true`
  says the account had no Spark and one has just been set up. For an
  account without a Spark the answer names another agent of the user's in
  GenTeam in its place (`stand_in`): what this document says of Spark
  then holds for that agent.
- **Nobody, for this account** (`code: genteam_unavailable`): the account
  cannot use GenTeam, and the answer says why. Tell the user that the call
  or text was not placed and that reason, and stop.
- **Nobody, from this agent** (the command itself is refused: this agent
  may not run `gsk genteam`): tell the user that this agent cannot place
  calls or send text messages and that their calls and texts are handled
  by Spark in GenTeam, and stop.

## Step 2: hand the task to Spark, once, whole, with no question to the user

`gsk genteam send --channel_id <channel_id> --content "<message>" --yes`
sends the request as the user (`--yes` answers the confirmation prompt of
the CLI, which otherwise aborts the send). Spark settles whatever the task
still lacks with the user itself and checks the account itself. So your
part is one message. What it turns on:

- **Ask the user nothing** about the call or the text, look no number up
  and confirm no target.
- **Write the number to reach in the message**, in full as the user gave
  it, with what you know of its country. When you hold no number, say so
  in the message: Spark finds a business's number itself and asks the user
  for a private one.
- **Write the task in full**, in your own words — Spark cannot read this
  conversation: what the user wants and whether it is a call or a text,
  who to reach, every fact and limit the user gave, when it is due, and
  what the task still lacks, named as open and never filled in by you.
- **Tell the user once**: their calls and texts are handled by Spark, what
  Spark is, and the link of the message you sent
  (`<link>?msg=<comet_message_id the send returned>`).
- **A second message is a new request** to Spark, not a change of the
  first: Spark may already have acted on the first.

## Step 3: read Spark's result

- **Read Spark's replies after your message**: `gsk genteam read
  --channel_id <channel_id> --after_message_id <the id your send
  returned>`. No reply yet, or a reply that only says Spark took the task
  or is dialing: the task is still with Spark; say so and give the link of
  your message again. The result is the reply that says how it went. Read
  again when the user writes to you about the task.
- **Give the user the reply whole**: its text, its link and its files. A
  reply that lists `attachments` carries files (a call's recording, its
  report, its transcript): save each one with `gsk genteam download
  --channel_id <channel_id> --attachment_ref
  <attachments[].attachment_ref>` and hand it over as a file of this
  conversation. A sentence that they are attached in the Spark
  conversation is not the files.
- **A reply that carries a card** is a question for the user, answered on
  that card in the Spark conversation.
- **What you know of the task is what Spark wrote**, as of the time it
  wrote it: no command here reads whether a call has been dialed, is on
  the line or is over, or whether a text was sent.

## Questions about the phone feature

- **A question about what the phone feature does or needs**, with no call
  asked for yet: answer in plain words that this account's calls and texts
  are placed by Spark, and where the user finds Spark (`gsk genteam
  spark` gives the link). A refusal code or the text of a refusal is never
  shown to the user.
- **A question how to get something done that a call is one step of** (a
  table booked by phone and the booking put into the calendar): Spark is
  an agent with the tools the user has connected, and goes on with what
  follows from a call's result. Say that the user asks Spark for the whole
  errand in one message.
