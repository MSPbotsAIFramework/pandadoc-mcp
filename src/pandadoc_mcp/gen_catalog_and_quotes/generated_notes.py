"""Vendor wording and flags for the catalog and quote tools (read by generated.py)."""
UNTESTED = True
PAGING_PARAMS = (("per_page", "page"),)
# No operation here returns a password, key or token, so nothing is withheld or excluded.
EFFECTS = {
    "pandadoc_create_catalog_item": "Creates a new item in the product catalog; calling it twice creates two items.",
    "pandadoc_update_catalog_item": "Changes the given fields of an existing catalog item (title, type, category, variants, bundle items). "
                                    "Documents that already use the item are not changed. The old values are not kept.",
    "pandadoc_delete_catalog_item": "Deletes the catalog item. PandaDoc documents no way to restore it, so treat it as permanent.",
    "pandadoc_update_quote": "Replaces the quote's details (currency, sections, settings, summary) in a draft document; "
                             "the old values are overwritten and not kept.",
    "pandadoc_batch_update_quotes": "Updates several quotes of one draft document at once; each quote's result is in results[] "
                                    "and some may fail while others succeed, so check every entry. Old values are overwritten.",
}
