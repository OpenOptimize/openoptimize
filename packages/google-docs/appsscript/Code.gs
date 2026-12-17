function onInstall(e) {
  onOpen(e);
}

function onOpen() {
  DocumentApp.getUi()
    .createAddonMenu()
    .addItem('Open brief sidebar', 'showSidebar')
    .addToUi();
}

function showSidebar() {
  var output = HtmlService.createHtmlOutputFromFile('sidebar').setTitle('OpenOptimize');
  DocumentApp.getUi().showSidebar(output);
}

// The contract with the sidebar. It must equal HOST_VERSION in src/host.ts: the sidebar refuses
// to work with a Code.gs from another release.
function hostVersion() {
  return 3;
}

function getLinkedBriefUrl() {
  var doc = DocumentApp.getActiveDocument();
  return PropertiesService.getUserProperties().getProperty('oo.brief.' + doc.getId()) || null;
}

function setLinkedBriefUrl(url) {
  if (typeof url !== 'string' || !/^https?:\/\//i.test(url.trim())) {
    throw new Error('Share link must start with http:// or https://');
  }
  var doc = DocumentApp.getActiveDocument();
  PropertiesService.getUserProperties().setProperty('oo.brief.' + doc.getId(), url.trim());
}

function clearLinkedBriefUrl() {
  var doc = DocumentApp.getActiveDocument();
  PropertiesService.getUserProperties().deleteProperty('oo.brief.' + doc.getId());
}

// The acknowledged revision is the last draft revision this Doc saw from this link: the one it
// last synced. A Doc that has never synced with the link has none, and this returns null, so the
// sidebar can ask before replacing a draft written elsewhere. Only a save records one.
// Releases before host version 2 recorded the brief's revision on connect too, under
// 'oo.revision.'. Those may never have been synced, so they are not read.
function rememberDraftRevision(docId, url, revision, afterSave) {
  if (DocumentApp.getActiveDocument().getId() !== docId) {
    throw new Error('The active Google Doc changed.');
  }
  // Keep the revision when a writer disconnects, without retaining the old share token.
  var digest = Utilities.computeDigest(Utilities.DigestAlgorithm.SHA_256, url);
  var key = 'oo.ack.' + docId + '.' + Utilities.base64EncodeWebSafe(digest);
  var properties = PropertiesService.getUserProperties();
  var lock = LockService.getUserLock();
  lock.waitLock(5000);
  try {
    var stored = properties.getProperty(key);
    if (afterSave && (stored === null || revision > Number(stored))) {
      properties.setProperty(key, String(revision));
      return revision;
    }
    return stored === null ? null : Number(stored);
  } finally {
    lock.releaseLock();
  }
}

function insertHeading(level, text) {
  if (level !== 2 && level !== 3) {
    throw new Error('Heading level must be 2 or 3');
  }
  var clean = typeof text === 'string' ? text.trim() : '';
  if (!clean) {
    throw new Error('Heading text cannot be empty');
  }

  var doc = DocumentApp.getActiveDocument();
  var article = articleTab_(doc);
  var body = article.body;
  var heading =
    level === 3 ? DocumentApp.ParagraphHeading.HEADING3 : DocumentApp.ParagraphHeading.HEADING2;

  // The cursor belongs to the open tab, so it only places the heading when that is the article.
  var cursor = articleIsOpen_(doc, article) ? doc.getCursor() : null;
  var inserted = null;
  if (cursor) {
    var node = cursor.getElement();
    while (node && node.getParent() && node.getParent().getType() !== DocumentApp.ElementType.BODY_SECTION) {
      node = node.getParent();
    }
    if (node && node.getParent() && node.getParent().getType() === DocumentApp.ElementType.BODY_SECTION) {
      var idx = body.getChildIndex(node);
      inserted = body.insertParagraph(idx + 1, clean);
    }
  }
  if (!inserted) {
    inserted = body.appendParagraph(clean);
  }
  inserted.setHeading(heading);
}

// A tab named "Brief" holds instructions for the writer: it and the tabs inside it are never
// scored or synced. The article is the first other top-level tab, so the score does not change with
// whichever tab the writer has open (getBody() reads the open tab).
function isBriefTab_(tab) {
  return String(tab.getTitle()).trim().toLowerCase() === 'brief';
}

function firstArticleTab_(tabs) {
  for (var i = 0; i < tabs.length; i++) {
    if (!isBriefTab_(tabs[i])) return tabs[i];
  }
  return null;
}

function countTabs_(tabs) {
  var n = tabs.length;
  for (var i = 0; i < tabs.length; i++) n += countTabs_(tabs[i].getChildTabs());
  return n;
}

function articleTab_(doc) {
  // Without the tabs API there is no telling the open tab from the Brief, so read nothing.
  if (typeof doc.getTabs !== 'function') throw new Error('This Google Doc cannot list its tabs, so OpenOptimize cannot tell the article from the Brief.');
  var tabs = doc.getTabs();
  var tab = firstArticleTab_(tabs);
  if (!tab) throw new Error('This Doc has no tab to score besides "Brief". Add a tab for the article.');
  return {
    tab: tab,
    body: tab.asDocumentTab().getBody(),
    // Named only when there are other tabs, so the sidebar can say which one it scores.
    title: countTabs_(tabs) > 1 ? tab.getTitle() : null,
  };
}

function articleIsOpen_(doc, article) {
  // When the open tab cannot be told apart, the heading goes at the end of the article instead.
  if (typeof doc.getActiveTab !== 'function') return false;
  return doc.getActiveTab().getId() === article.tab.getId();
}

function readDocument() {
  var doc = DocumentApp.getActiveDocument();
  var article = articleTab_(doc);
  var body = article.body;
  var elements = [];
  var imageCount = 0;

  var count = body.getNumChildren();
  for (var i = 0; i < count; i++) {
    var child = body.getChild(i);
    var type = child.getType();

    if (type === DocumentApp.ElementType.PARAGRAPH) {
      var p = child.asParagraph();
      var pData = extractContainer_(p);
      imageCount += pData.images;
      elements.push({
        kind: 'paragraph',
        heading: headingLevel_(p.getHeading()),
        runs: pData.runs,
        images: pData.images,
      });
    } else if (type === DocumentApp.ElementType.LIST_ITEM) {
      var item = child.asListItem();
      var itemData = extractContainer_(item);
      imageCount += itemData.images;
      elements.push({
        kind: 'listItem',
        ordered: isOrderedGlyph_(item.getGlyphType()),
        nesting: item.getNestingLevel(),
        runs: itemData.runs,
        images: itemData.images,
      });
    } else if (type === DocumentApp.ElementType.TABLE) {
      var table = child.asTable();
      var rows = [];
      for (var r = 0; r < table.getNumRows(); r++) {
        var row = table.getRow(r);
        var cells = [];
        for (var c = 0; c < row.getNumCells(); c++) {
          var cell = row.getCell(c);
          var paragraphs = [];
          var cellImages = 0;
          for (var k = 0; k < cell.getNumChildren(); k++) {
            var cellChild = cell.getChild(k);
            var ct = cellChild.getType();
            if (ct === DocumentApp.ElementType.PARAGRAPH || ct === DocumentApp.ElementType.LIST_ITEM) {
              var cData = extractContainer_(cellChild);
              cellImages += cData.images;
              paragraphs.push(cData.runs);
            }
          }
          imageCount += cellImages;
          cells.push({ paragraphs: paragraphs, images: cellImages });
        }
        rows.push({ cells: cells });
      }
      elements.push({ kind: 'table', rows: rows });
    } else if (type === DocumentApp.ElementType.HORIZONTAL_RULE) {
      elements.push({ kind: 'hr' });
    }
  }

  return {
    docId: doc.getId(),
    title: doc.getName(),
    articleTab: article.title,
    elements: elements,
    imageCount: imageCount,
  };
}

function headingLevel_(heading) {
  switch (heading) {
    case DocumentApp.ParagraphHeading.TITLE:
    case DocumentApp.ParagraphHeading.HEADING1:
      return 1;
    case DocumentApp.ParagraphHeading.HEADING2:
      return 2;
    case DocumentApp.ParagraphHeading.HEADING3:
      return 3;
    case DocumentApp.ParagraphHeading.HEADING4:
      return 4;
    case DocumentApp.ParagraphHeading.HEADING5:
      return 5;
    case DocumentApp.ParagraphHeading.HEADING6:
      return 6;
    default:
      return 0;
  }
}

function isOrderedGlyph_(glyph) {
  return (
    glyph === DocumentApp.GlyphType.NUMBER ||
    glyph === DocumentApp.GlyphType.LATIN_UPPER ||
    glyph === DocumentApp.GlyphType.LATIN_LOWER ||
    glyph === DocumentApp.GlyphType.ROMAN_UPPER ||
    glyph === DocumentApp.GlyphType.ROMAN_LOWER
  );
}

function extractContainer_(container) {
  var runs = [];
  var images = typeof container.getPositionedImages === 'function' ? container.getPositionedImages().length : 0;
  var num = container.getNumChildren();
  for (var i = 0; i < num; i++) {
    var child = container.getChild(i);
    var type = child.getType();
    if (type === DocumentApp.ElementType.TEXT) {
      appendTextRuns_(child.asText(), runs);
    } else if (type === DocumentApp.ElementType.INLINE_IMAGE) {
      images += 1;
    }
  }
  return { runs: runs, images: images };
}

function appendTextRuns_(textEl, out) {
  var raw = textEl.getText();
  if (!raw) return;
  var indices = textEl.getTextAttributeIndices();
  for (var i = 0; i < indices.length; i++) {
    var start = indices[i];
    var end = i + 1 < indices.length ? indices[i + 1] : raw.length;
    var slice = raw.slice(start, end);
    if (!slice) continue;
    var run = { text: slice };
    if (textEl.isBold(start)) run.bold = true;
    if (textEl.isItalic(start)) run.italic = true;
    if (textEl.isStrikethrough(start)) run.strike = true;
    var link = textEl.getLinkUrl(start);
    if (link) run.link = link;
    out.push(run);
  }
}
