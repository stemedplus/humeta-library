/* HuMeta variable catalog: pick variables across datasets and get a data request list.
   Metadata only. Mirrors oem/catalog.py in the HuMeta Portal (search, comparability, request lists, R script). */
(function (root) {
  "use strict";
  var ACCESS = {
    open: "Open: download from the record",
    request: "Restricted: request access from the authors on the record's page",
    unknown: "See the record: the data file isn't in this record or a linked one"
  };

  function key(v) { return v.dataset + "::" + v.variable; }
  function instrumentKey(v) { return v.instrument_id || (v.instrument_doi ? "doi:" + v.instrument_doi : ""); }

  function search(cat, f) {
    var words = (f.text || "").toLowerCase().split(/\s+/).filter(Boolean);
    return (cat.variables || []).filter(function (v) {
      if (f.construct && v.construct_id !== f.construct) return false;
      if (f.instrument && instrumentKey(v) !== f.instrument) return false;
      if (f.standard === true && !v.standard) return false;
      if (f.standard === false && v.standard) return false;
      var hay = [v.variable, v.label, v.construct, v.item_wording, v.column].join(" ").toLowerCase();
      return words.every(function (w) { return hay.indexOf(w) !== -1; });
    });
  }

  function points(values) {
    return (values || "").split(/;\s*/).filter(function (p) { return p.indexOf("=") !== -1; }).length;
  }

  function uniq(xs) { return xs.filter(function (x, i) { return xs.indexOf(x) === i; }); }

  function comparability(chosen, labels) {
    var groups = {}, order = [], notes = [];
    chosen.forEach(function (v) {
      var k = v.construct_id || v.standard || (v.construct || "").toLowerCase();
      if (!k) return;
      if (!groups[k]) { groups[k] = []; order.push(k); }
      groups[k].push(v);
    });
    order.forEach(function (k) {
      var vs = groups[k];
      if (uniq(vs.map(function (v) { return v.dataset; })).length < 2) return;
      var name = (labels.constructs || {})[k] || vs[0].construct || k;
      var inst = uniq(vs.map(function (v) {
        return ((labels.instruments || {})[v.instrument_id] || v.instrument_id) ||
          (v.instrument_doi ? (v.instrument_name || "published instrument") + " (doi:" + v.instrument_doi + ")" : "") ||
          "own items";
      })).sort();
      if (inst.length > 1) {
        notes.push(name + ": measured with different instruments (" + inst.join(", ") + "). Scores are not on the same " +
          "scale: compare within instrument, standardize, or model the instrument as a factor.");
      }
      var pts = uniq(vs.map(function (v) { return points(v.values); }).filter(Boolean)).sort();
      if (pts.length > 1) {
        notes.push(name + ": response scales differ (" + pts.map(function (n) { return n + " points"; }).join(", ") +
          "). Check the values in each data dictionary before combining.");
      }
    });
    return notes;
  }

  function citation(d) {
    var authors = (d.creators || []).join("; ") || "Unknown authors";
    var year = (d.date || "").slice(0, 4) || "n.d.";
    var doi = d.data_doi || d.doi;
    return authors + " (" + year + "). " + d.title + " [Data set]. STEMEd+ Commons Library." +
      (doi ? " https://doi.org/" + doi : " " + (d.url || ""));
  }

  function requestList(cat, keys, labels) {
    var wanted = {}, per = {}, order = [];
    keys.forEach(function (k) { wanted[k] = true; });
    var chosen = (cat.variables || []).filter(function (v) { return wanted[key(v)]; });
    chosen.forEach(function (v) {
      if (!per[v.dataset]) { per[v.dataset] = []; order.push(v.dataset); }
      per[v.dataset].push(v);
    });
    var rank = { open: 0, request: 1, unknown: 2 };
    var datasets = order.map(function (id) {
      var d = Object.assign({ id: id }, cat.datasets[id]);
      d.access_note = ACCESS[d.access];
      d.citation = citation(d);
      d.columns = per[id].map(function (v) { return { column: v.column, variable: v.variable, label: v.label }; });
      return d;
    }).sort(function (a, b) {
      return (rank[a.access] - rank[b.access]) || a.title.toLowerCase().localeCompare(b.title.toLowerCase());
    });
    return { variables: chosen.length, datasets: datasets, comparability: comparability(chosen, labels || {}) };
  }

  function csvCell(x) {
    x = String(x == null ? "" : x);
    return /[",\n\r]/.test(x) ? '"' + x.replace(/"/g, '""') + '"' : x;
  }

  function requestCsv(req) {
    var rows = [["dataset", "doi", "access", "where_to_get_it", "data_files", "column_in_file", "humeta_variable", "label",
                 "license", "cite_as"]];
    req.datasets.forEach(function (d) {
      d.columns.forEach(function (c) {
        rows.push([d.title, d.data_doi || d.doi, d.access_note, d.data_url, (d.data_files || []).join("; "), c.column,
                   c.variable, c.label, (d.licenses || []).join("; "), d.citation]);
      });
    });
    return rows.map(function (r) { return r.map(csvCell).join(","); }).join("\r\n") + "\r\n";
  }

  function rString(x) { return '"' + String(x).replace(/\\/g, "\\\\").replace(/"/g, '\\"') + '"'; }

  function requestR(req) {
    var lines = ["# HuMeta data request: read each downloaded file, keep the chosen columns, and stack them.",
      "# 1. Download each data file into this folder (open files: from the record; restricted: after the",
      "#    authors grant access). 2. Set each file name below. 3. Run.", "",
      "library(dplyr)", "library(readr)  # use readxl::read_excel() for .xlsx files", "", "parts <- list()"];
    req.datasets.forEach(function (d) {
      var file = (d.data_files && d.data_files[0]) || "DATA-FILE.csv";
      var mapping = d.columns.map(function (c) { return c.variable + " = " + rString(c.column); }).join(", ");
      lines.push("", "# " + d.title + " (" + d.access_note + ")", "# Cite: " + d.citation,
        "x <- read_csv(" + rString(file) + ", col_types = cols(.default = 'c'))",
        "parts[[" + rString(d.data_doi || d.doi || d.id) + "]] <- x |> select(any_of(c(" + mapping + ")))");
    });
    lines.push("", "combined <- bind_rows(parts, .id = 'dataset')",
      "# Columns are read as text: convert types after checking each data dictionary.",
      "write_csv(combined, 'humeta-combined.csv')");
    if (req.comparability.length) {
      lines.push("", "# Before analyzing, note:");
      req.comparability.forEach(function (n) { lines.push("# - " + n); });
    }
    return lines.join("\n") + "\n";
  }

  function requestMarkdown(req) {
    var lines = ["# Your HuMeta data request: " + req.variables + " variables from " + req.datasets.length + " datasets", ""];
    if (req.comparability.length) {
      lines.push("## Before you combine", "");
      req.comparability.forEach(function (n) { lines.push("* " + n); });
      lines.push("");
    }
    lines.push("## Datasets to get", "");
    req.datasets.forEach(function (d, i) {
      lines.push("### " + (i + 1) + ". " + d.title, "", "* **Access:** " + d.access_note + ".",
        "* **Where:** " + d.data_url + ((d.data_files || []).length ? " (file: " + d.data_files.join(", ") + ")" : ""),
        "* **License:** " + ((d.licenses || []).join("; ") || "see the record"), "* **Cite:** " + d.citation,
        "* **Columns:** " + d.columns.map(function (c) { return "`" + c.column + "` → `" + c.variable + "`"; }).join("; "), "");
    });
    lines.push("Use each dataset only as its license and the participants' consent allow. The HuMeta variable catalog " +
      "holds descriptions only; the data stay in the STEMEd+ Commons Library.");
    return lines.join("\n") + "\n";
  }

  var api = { key: key, instrumentKey: instrumentKey, search: search, comparability: comparability, requestList: requestList, requestCsv: requestCsv,
              requestR: requestR, requestMarkdown: requestMarkdown, citation: citation };
  if (typeof module !== "undefined" && module.exports) { module.exports = api; }
  root.HuMetaCatalog = api;

  // ---------------------------------------------------------------- the page
  if (typeof document === "undefined") return;
  var app = document.getElementById("variables-app");
  if (!app) return;
  var labels = JSON.parse(document.getElementById("catalog-labels").textContent);
  var picked = {}, cat = null, shown = [];
  var el = function (id) { return document.getElementById(id); };
  function esc(x) {
    return String(x == null ? "" : x).replace(/[&<>"]/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c];
    });
  }
  function download(name, text, type) {
    var a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([text], { type: type }));
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
  }
  function options(select, ids, names) {
    ids.sort(function (a, b) { return (names[a] || a).localeCompare(names[b] || b); }).forEach(function (id) {
      var o = document.createElement("option");
      o.value = id;
      o.textContent = names[id] || id;
      select.appendChild(o);
    });
  }
  function filters() {
    return { construct: el("vc").value, instrument: el("vi").value, text: el("vq").value };
  }
  function render() {
    var f = filters(), withStd = el("vs").checked;
    shown = search(cat, f);
    if (withStd && (f.construct || f.instrument)) {
      var ds = {};
      shown.forEach(function (v) { ds[v.dataset] = true; });
      search(cat, { standard: true }).forEach(function (v) { if (ds[v.dataset] && shown.indexOf(v) === -1) shown.push(v); });
    } else if (!withStd) {
      shown = shown.filter(function (v) { return !v.standard; });
    }
    var nds = uniq(shown.map(function (v) { return v.dataset; })).length;
    el("vcount").textContent = shown.length + " variable" + (shown.length === 1 ? "" : "s") + " in " + nds + " dataset" + (nds === 1 ? "" : "s");
    el("vrows").innerHTML = shown.slice(0, 2000).map(function (v) {
      var d = cat.datasets[v.dataset];
      return '<tr><td><input type="checkbox" data-key="' + esc(key(v)) + '"' + (picked[key(v)] ? " checked" : "") +
        ' aria-label="Pick ' + esc(v.variable) + '"></td><td><code>' + esc(v.variable) + "</code></td><td>" + esc(v.label) +
        "</td><td>" + esc(v.construct || (labels.constructs[v.construct_id] || "") || (v.standard ? "Standard variable" : "")) +
        "</td><td>" + esc(labels.instruments[instrumentKey(v)] || "") + '</td><td class="note">' + esc(v.values) +
        "</td><td>" + esc(v.item_wording) + '</td><td><a href="' + esc(d.url) + '">' + esc(d.title) + "</a></td><td>" +
        esc(d.access) + "</td></tr>";
    }).join("");
    request();
  }
  function request() {
    var keys = Object.keys(picked).filter(function (k) { return picked[k]; });
    var box = el("vrequest");
    if (!keys.length) { box.hidden = true; return; }
    var req = requestList(cat, keys, labels);
    box.hidden = false;
    el("vreqtitle").textContent = "Your data request: " + req.variables + " variable" + (req.variables === 1 ? "" : "s") +
      " from " + req.datasets.length + " dataset" + (req.datasets.length === 1 ? "" : "s");
    el("vreqbody").innerHTML = req.comparability.map(function (n) { return '<p class="warnbox">⚠️ ' + esc(n) + "</p>"; }).join("") +
      "<ol>" + req.datasets.map(function (d) {
        return '<li><strong><a href="' + esc(d.data_url) + '">' + esc(d.title) + "</a></strong><br>" + esc(d.access_note) +
          ((d.data_files || []).length ? " · file: " + esc(d.data_files.join(", ")) : "") + "<br>Columns: " +
          d.columns.map(function (c) { return "<code>" + esc(c.column) + "</code> → <code>" + esc(c.variable) + "</code>"; }).join("; ") +
          '<br><span class="note">Cite: ' + esc(d.citation) + "</span></li>";
      }).join("") + "</ol>";
    box.req = req;
  }
  el("vrows").addEventListener("change", function (e) {
    if (e.target.dataset.key) { picked[e.target.dataset.key] = e.target.checked; request(); }
  });
  ["vc", "vi", "vs"].forEach(function (id) { el(id).addEventListener("change", render); });
  el("vq").addEventListener("input", render);
  el("vall").addEventListener("click", function () { shown.forEach(function (v) { picked[key(v)] = true; }); render(); });
  el("vnone").addEventListener("click", function () { picked = {}; render(); });
  el("vcsv").addEventListener("click", function () { download("humeta-data-request.csv", requestCsv(el("vrequest").req), "text/csv"); });
  el("vmd").addEventListener("click", function () { download("humeta-data-request.md", requestMarkdown(el("vrequest").req), "text/markdown"); });
  el("vr").addEventListener("click", function () { download("humeta-combine.R", requestR(el("vrequest").req), "text/plain"); });
  fetch(app.getAttribute("data-src")).then(function (r) { return r.json(); }).then(function (data) {
    cat = data;
    var cs = uniq(cat.variables.map(function (v) { return v.construct_id; }).filter(Boolean));
    var is = uniq(cat.variables.map(instrumentKey).filter(Boolean));
    cat.variables.forEach(function (v) {  // published instruments not in the Library, by DOI
      if (v.instrument_doi && !labels.instruments["doi:" + v.instrument_doi]) {
        labels.instruments["doi:" + v.instrument_doi] = (v.instrument_name || v.instrument_doi) + " (not in the Library)";
      }
    });
    options(el("vc"), cs, labels.constructs);
    options(el("vi"), is, labels.instruments);
    var want = new URLSearchParams(location.search);
    if (want.get("construct")) el("vc").value = want.get("construct");
    if (want.get("instrument")) el("vi").value = want.get("instrument");
    if (!cat.variables.length) {
      el("vempty").hidden = false;
      el("vtable").hidden = true;
      return;
    }
    render();
  }).catch(function () { el("vcount").textContent = "Couldn't load the catalog. Try again later."; });
})(typeof window !== "undefined" ? window : globalThis);
