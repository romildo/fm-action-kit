"""Preserve unmanaged Thunar XML elements while managing explicit unique IDs."""

from __future__ import annotations

import json
from xml.dom import Node, minidom
from xml.parsers.expat import ExpatError
from xml.sax.saxutils import escape, quoteattr

from .files import ManagementError, sha


def parse_document(data: bytes):
    try:
        text = data.decode("utf-8-sig")
        if "<!DOCTYPE" in text or "<!ENTITY" in text:
            raise ManagementError("DTD/entity declarations in UCA XML are not supported")
        doc = minidom.parseString(text)
    except (UnicodeError, ExpatError) as exc:
        raise ManagementError(f"Invalid UTF-8 Thunar UCA XML: {exc}") from exc
    if doc.documentElement.tagName != "actions" or doc.documentElement.namespaceURI:
        raise ManagementError("Expected a Thunar <actions> root")
    return doc


def indexed(doc) -> dict:
    result = {}
    for action in doc.documentElement.childNodes:
        if action.nodeType != Node.ELEMENT_NODE or action.tagName != "action":
            continue
        identities = [
            child for child in action.childNodes
            if child.nodeType == Node.ELEMENT_NODE and child.tagName == "unique-id"
        ]
        if not identities:
            continue  # Preserve legacy entries with no ID.
        if len(identities) != 1:
            raise ManagementError("Thunar action contains multiple unique-id elements")
        identity = identities[0]
        if any(n.nodeType not in (Node.TEXT_NODE, Node.CDATA_SECTION_NODE)
               for n in identity.childNodes):
            raise ManagementError("Invalid Thunar unique-id element")
        key = "".join(n.data for n in identity.childNodes).strip()
        if not key:
            continue
        if key in result:
            raise ManagementError(f"Duplicate Thunar unique-id: {key}")
        result[key] = action
    return result


def _semantic(node):
    if node.nodeType == Node.ELEMENT_NODE:
        attrs = sorted((attr.name, attr.value) for attr in node.attributes.values())
        has_children = any(child.nodeType == Node.ELEMENT_NODE for child in node.childNodes)
        children = [
            _semantic(child) for child in node.childNodes
            if not (has_children and child.nodeType == Node.TEXT_NODE and not child.data.strip())
        ]
        return node.tagName, attrs, children
    if node.nodeType in (Node.TEXT_NODE, Node.CDATA_SECTION_NODE):
        return "text", node.data
    return node.nodeType, node.toxml()


def entry_hash(node) -> str:
    # Ignore indentation and attribute ordering, but not command/label text,
    # translations, comments, child order or unknown fields.
    return sha(json.dumps(_semantic(node), ensure_ascii=False).encode())


def merge(doc, existing: dict, old: dict, new: dict) -> None:
    """Replace entries in place; append new ones; leave every other node alone."""
    root = doc.documentElement
    for key in old:
        node = existing.get(key)
        if node is None:
            continue
        if key in new:
            if entry_hash(node) != entry_hash(new[key]):
                root.replaceChild(doc.importNode(new[key], deep=True), node)
        else:
            root.removeChild(node)
    for key, node in new.items():
        if key not in existing:
            root.appendChild(doc.createTextNode("\n  "))
            root.appendChild(doc.importNode(node, deep=True))
    if new and root.lastChild and root.lastChild.nodeType == Node.ELEMENT_NODE:
        root.appendChild(doc.createTextNode("\n"))


def serialize_document(doc) -> bytes:
    """Serialize UTF-8 while preserving character-reference whitespace.

    minidom.toxml emits literal newlines/tabs in attributes and literal CRs
    in text; reparsing normalizes them and can change unmanaged commands.
    """
    def render(node):
        if node.nodeType == Node.ELEMENT_NODE:
            attrs = "".join(f" {a.name}={quoteattr(a.value)}" for a in node.attributes.values())
            if not node.childNodes:
                return f"<{node.tagName}{attrs}/>"
            children = "".join(render(child) for child in node.childNodes)
            return f"<{node.tagName}{attrs}>{children}</{node.tagName}>"
        if node.nodeType == Node.TEXT_NODE:
            return escape(node.data, {"\r": "&#13;"})
        return node.toxml()

    body = "".join(render(node) for node in doc.childNodes)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n' + body + "\n").encode("utf-8")
