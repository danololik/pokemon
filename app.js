const PRODUCT_ORDER = [
  ["booster", "BOOSTER"],
  ["bundle", "BUNDLE"],
  ["box", "BOX"],
  ["etb", "ETB"]
];

async function loadData() {
  const response = await fetch(`data/products.json?v=${Date.now()}`);
  if (!response.ok) throw new Error("Nepodařilo se načíst data.");
  return response.json();
}

function formatPrice(price) {
  return price == null ? "---" : new Intl.NumberFormat("cs-CZ").format(price) + " Kč";
}

function productRow(product, label) {
  const row = document.createElement("div");
  const status = product?.status ?? "unknown";
  row.className = `product-row ${status}`;

  const labelEl = document.createElement("span");
  labelEl.className = "product-label";
  labelEl.textContent = label;

  let priceEl;
  if (product?.url && status !== "unknown") {
    priceEl = document.createElement("a");
    priceEl.href = product.url;
    priceEl.target = "_blank";
    priceEl.rel = "noopener noreferrer";
    priceEl.title = [
      "Otevřít přesnou stránku produktu",
      product.last_checked ? `Poslední kontrola: ${product.last_checked}` : "",
      product.source_name ? `Zdroj: ${product.source_name}` : ""
    ].filter(Boolean).join("\n");
  } else {
    priceEl = document.createElement("span");
  }

  priceEl.className = "product-price";
  priceEl.textContent = formatPrice(product?.price);
  row.append(labelEl, priceEl);
  return row;
}

function render(data) {
  document.getElementById("updatedAt").textContent =
    `Poslední aktualizace: ${data.updated_at}`;

  const head = document.getElementById("tableHead");
  const body = document.getElementById("tableBody");
  head.innerHTML = "";
  body.innerHTML = "";

  const headerRow = document.createElement("tr");
  const editionHeader = document.createElement("th");
  editionHeader.textContent = "Edice";
  headerRow.appendChild(editionHeader);

  for (const shop of data.shops) {
    const th = document.createElement("th");
    th.textContent = shop.name;
    headerRow.appendChild(th);
  }
  head.appendChild(headerRow);

  for (const edition of data.editions) {
    const tr = document.createElement("tr");
    const editionCell = document.createElement("th");

    const name = document.createElement("span");
    name.className = "edition-name";
    name.textContent = edition.name;

    const date = document.createElement("span");
    date.className = "release-date";
    date.textContent = edition.release_date
      ? `Vydání: ${edition.release_date}`
      : "Datum vydání neuvedeno";

    editionCell.append(name, date);
    tr.appendChild(editionCell);

    for (const shop of data.shops) {
      const td = document.createElement("td");
      const products = edition.offers?.[shop.id] ?? {};

      for (const [key, label] of PRODUCT_ORDER) {
        td.appendChild(productRow(products[key], label));
      }
      tr.appendChild(td);
    }
    body.appendChild(tr);
  }
}

loadData()
  .then(render)
  .catch(error => {
    document.getElementById("updatedAt").textContent = error.message;
    console.error(error);
  });