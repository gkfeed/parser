# gkfeed parser

Turns external sources into items for user subscriptions. A dispatcher decides what to poll, and interchangeable workers do the polling.

## Language

### Polling

**Feed**:
A user's subscription to one source.
_Avoid_: Channel, source

**Dispatcher**:
The side that owns everything known about a **Feed**: its schedule, its **Items** and its **Feed Context**.
_Avoid_: Scheduler, master

**Worker**:
The side that reads a source for one poll of a **Feed**. It keeps nothing between polls, so any worker can take the next one.
_Avoid_: Parser instance

**Feed Context**:
What the **Dispatcher** tells a **Worker** about a **Feed**'s past so that the worker can adjust its behavior. Few feeds need it, and it may always be empty.
_Avoid_: Parser memory, state, markers

### Results

**Item**:
An entry in a **Feed**, addressed to the user.
_Avoid_: Post, entry, message

**Feed Notice**:
An **Item** about the **Feed** itself rather than a publication from its source, such as "not updating" or "renamed".
_Avoid_: Service item, error item, marker

**Marker**:
Something a **Worker** tells the **Dispatcher** about a **Feed**, such as when to poll it again. It is never addressed to the user, and it is not handed back as **Feed Context**.
_Avoid_: Note, flag, state

### Source identity

**Renamed Account**:
The account a **Feed** follows, now found under a different name.
_Avoid_: Moved, reassigned

**Reassigned Name**:
The name a **Feed** points to, now used by a different account. It says nothing about where the original account went: it may be a **Renamed Account** or gone.
_Avoid_: Renamed, taken over
