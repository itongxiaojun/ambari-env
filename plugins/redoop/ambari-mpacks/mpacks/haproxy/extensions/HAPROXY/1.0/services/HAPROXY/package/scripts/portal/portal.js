/* Ambari HAProxy service portal: catalog + Wujie/iframe/tab embedding. */
(function () {
  "use strict";

  var state = { manifest: null, currentId: null, wujieName: null, iframe: null };

  function byId(id) { return document.getElementById(id); }

  function text(value) { return value == null ? "" : String(value); }

  function setStatus(message, isError) {
    var node = byId("status");
    node.textContent = text(message);
    node.className = "status" + (isError ? " error" : "");
  }

  function safeUrl(url) {
    return typeof url === "string" && /^https?:\/\//i.test(url);
  }

  function findLink(id) {
    if (!state.manifest || !Array.isArray(state.manifest.links)) { return null; }
    for (var i = 0; i < state.manifest.links.length; i++) {
      if (state.manifest.links[i].id === id) { return state.manifest.links[i]; }
    }
    return null;
  }

  function cleanup() {
    if (state.wujieName && window.Wujie && typeof window.Wujie.destroyApp === "function") {
      try { window.Wujie.destroyApp(state.wujieName); } catch (error) { /* best effort */ }
    }
    state.wujieName = null;
    state.iframe = null;
    byId("embed").innerHTML = "";
  }

  function renderCatalog(filter) {
    var catalog = byId("catalog");
    catalog.innerHTML = "";
    var links = (state.manifest && Array.isArray(state.manifest.links)) ? state.manifest.links : [];
    var needle = (filter || "").trim().toLowerCase();
    var groups = {};
    var order = [];
    links.forEach(function (link) {
      var haystack = [link.service, link.label, link.name, link.url, link.id].join(" ").toLowerCase();
      if (needle && haystack.indexOf(needle) === -1) { return; }
      var service = text(link.service) || "Other";
      if (!groups[service]) { groups[service] = []; order.push(service); }
      groups[service].push(link);
    });
    order.sort();
    if (!order.length) {
      var empty = document.createElement("div");
      empty.className = "empty";
      empty.textContent = links.length ? "No matching services." : "No proxied services are published yet.";
      catalog.appendChild(empty);
      return;
    }
    order.forEach(function (service) {
      var title = document.createElement("div");
      title.className = "group-title";
      title.textContent = service;
      catalog.appendChild(title);
      groups[service].forEach(function (link) {
        var button = document.createElement("button");
        button.type = "button";
        button.className = "item" + (link.id === state.currentId ? " active" : "");
        button.dataset.app = link.id;
        button.appendChild(document.createTextNode(text(link.label) || link.id));
        var badge = document.createElement("span");
        badge.className = "badge";
        badge.textContent = link.embed || "tab";
        button.appendChild(badge);
        button.addEventListener("click", function () { open(link.id, true, true); });
        catalog.appendChild(button);
      });
    });
  }

  function setActions(link) {
    var actions = byId("link-actions");
    actions.innerHTML = "";
    if (!link) { return; }
    var newTab = document.createElement("a");
    newTab.className = "button";
    newTab.href = link.url;
    newTab.target = "_blank";
    newTab.rel = "noopener noreferrer";
    newTab.textContent = "Open in new tab";
    actions.appendChild(newTab);
    if (link.embed === "wujie") {
      var iframe = document.createElement("button");
      iframe.type = "button";
      iframe.className = "button";
      iframe.textContent = "Reload embedded app";
      iframe.addEventListener("click", function () { open(link.id, false, false); });
      actions.appendChild(iframe);
    }
  }

  function showError(link, message) {
    cleanup();
    var box = document.createElement("div");
    box.className = "placeholder error";
    box.textContent = message;
    var line = document.createElement("div");
    line.style.marginTop = "12px";
    var linkNode = document.createElement("a");
    linkNode.href = link.url;
    linkNode.target = "_blank";
    linkNode.rel = "noopener noreferrer";
    linkNode.textContent = "Open this service in a new tab instead";
    line.appendChild(linkNode);
    box.appendChild(line);
    byId("embed").appendChild(box);
    setStatus(message, true);
  }

  function startWujie(link) {
    if (!window.Wujie || typeof window.Wujie.startApp !== "function") {
      showError(link, "Wujie runtime is not available; open the service in a new tab.");
      return;
    }
    var container = document.createElement("div");
    container.className = "wujie-host";
    container.id = "wujie-host";
    byId("embed").appendChild(container);
    state.wujieName = link.id;
    setStatus("Loading " + link.label + " with Wujie...");
    var name = link.id;
    try {
      window.Wujie.startApp({
        name: name,
        url: link.url,
        el: container,
        sync: true,
        alive: false,
        attrs: { src: window.location.origin + "/__wujie_empty.html" },
        fetch: function (url, options) {
          var opts = Object.assign({}, options || {});
          opts.credentials = "include";
          return window.fetch(url, opts);
        },
        loadError: function (url, error) {
          showError(link, "Wujie could not load " + text(url) + ": " +
            (error && error.message ? error.message : text(error)));
        }
      }).then(function () {
        setStatus("Wujie embedded: " + link.label);
      }).catch(function (error) {
        showError(link, "Wujie failed for " + link.label + ": " +
          (error && error.message ? error.message : text(error)));
      });
    } catch (error) {
      showError(link, "Wujie failed for " + link.label + ": " +
        (error && error.message ? error.message : text(error)));
    }
  }

  function startIframe(link) {
    var frame = document.createElement("iframe");
    frame.src = link.url;
    frame.title = link.label;
    frame.setAttribute("referrerpolicy", "no-referrer");
    frame.setAttribute("allowfullscreen", "");
    byId("embed").appendChild(frame);
    state.iframe = frame;
    setStatus("Embedded with iframe: " + link.label);
  }

  function startTab(link, fromClick) {
    var box = document.createElement("div");
    box.className = "placeholder";
    box.appendChild(document.createTextNode(
      "\"" + link.label + "\" is configured for a new browser tab."));
    var line = document.createElement("div");
    line.style.marginTop = "12px";
    var open = document.createElement("a");
    open.className = "button";
    open.href = link.url;
    open.target = "_blank";
    open.rel = "noopener noreferrer";
    open.textContent = "Open " + link.label;
    line.appendChild(open);
    box.appendChild(line);
    byId("embed").appendChild(box);
    setStatus("Open in a new tab: " + link.label);
    if (fromClick) { window.open(link.url, "_blank", "noopener"); }
  }

  function open(id, push, fromClick) {
    var link = findLink(id);
    if (!link) {
      cleanup();
      state.currentId = null;
      setStatus("Unknown service id: " + id, true);
      return;
    }
    if (!safeUrl(link.url)) {
      showError(link, "The portal manifest contains an invalid URL.");
      return;
    }
    if (push) {
      history.pushState({ app: id }, "", "?app=" + encodeURIComponent(id));
    }
    cleanup();
    state.currentId = id;
    byId("link-title").textContent = link.label;
    byId("link-url").textContent = link.url + (link.embed_verified ? "  (verified " + link.embed + ")" : "");
    setActions(link);
    renderCatalog(byId("search").value);
    if (link.embed === "wujie") {
      startWujie(link);
    } else if (link.embed === "iframe") {
      startIframe(link);
    } else {
      startTab(link, fromClick);
    }
  }

  function loadManifest() {
    return fetch("/__ambari/portal.json", { credentials: "same-origin" })
      .then(function (response) {
        if (!response.ok) { throw new Error("portal manifest HTTP " + response.status); }
        return response.json();
      })
      .then(function (manifest) {
        state.manifest = manifest;
        if (manifest.title) {
          byId("portal-title").textContent = manifest.title;
          document.title = manifest.title;
        }
        renderCatalog(byId("search").value);
        return manifest;
      });
  }

  function route() {
    var params = new URLSearchParams(window.location.search);
    var app = params.get("app");
    if (app && app !== state.currentId) {
      open(app, false, false);
    }
  }

  function boot() {
    loadManifest().then(function () {
      route();
      if (!state.currentId) { setStatus("Select a service from the catalog."); }
    }).catch(function (error) {
      setStatus("Could not load the portal manifest: " + (error && error.message ? error.message : text(error)), true);
    });
    byId("search").addEventListener("input", function () { renderCatalog(this.value); });
    byId("refresh").addEventListener("click", function () {
      loadManifest().then(function () {
        if (state.currentId) { open(state.currentId, false, false); }
      }).catch(function (error) {
        setStatus("Could not reload the portal manifest: " + text(error && error.message), true);
      });
    });
    window.addEventListener("popstate", route);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})();
