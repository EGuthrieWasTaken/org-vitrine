"""The projection: the only code that turns backend items into data a page may show.

``projector.py`` builds a ``PublicItem`` from named fields (an allow-list). Nothing else in the
service produces template data, and nothing removes fields from a backend response.
"""
