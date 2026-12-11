"""Voice and video calls (owner, 2026-12-02): call someone who is online in the chat and talk to them
(camera on or off), without depending on Teams or any calling company.

Audio goes straight between the two browsers (WebRTC). Kamilora only passes the short messages that set
a call up - ring, answer, hang up, and the browsers' connection details - over the chat's existing
live connection (Synapse's server-sent events, ``core.cache.publish_to_user``). Nothing is recorded:
the only thing stored is a call log (who, when, how it ended).

When the two browsers can't reach each other directly (firewalls, separate networks), they use a
relay server the company runs itself (coturn). Its address and shared secret come from environment
variables (see ``services.ice_servers``); without them calls work on the same network only.
"""
