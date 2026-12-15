"""Website: a company's public site (Kamilora Phase 7a).

A company builds its public website here: pages made of blocks, news and
events, a media library, forms with an inbox for what visitors send, the
menus, the look, and the hostnames the site answers on. Everything under
``/website/public`` is read by anyone, with no sign-in: it finds the
company from the request's hostname (``web_domains``) and serves published
content only.

Dependencies, one way: ``chatter`` (pages, posts, events and forms have
audit trails), ``users`` (who published) and ``company`` (the site's
defaults: name, logo, contact details). It imports no business module.
Content that belongs to another app (a school's term dates, an "apply now"
panel) reaches the site through ``sources.register_block_source``, which
that app calls; nothing here imports from it.
"""
