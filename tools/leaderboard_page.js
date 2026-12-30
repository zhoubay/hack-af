// Without JavaScript the table and every row's details remain visible.
const table = document.querySelector("#promotions table")
const download = document.querySelector("#export")
const help = document.querySelector("#help")
const guide = document.querySelector("dialog")

for (const button of document.querySelectorAll(".end button")) {
  const detail = document.getElementById(button.getAttribute("aria-controls"))
  detail.hidden = true
  button.setAttribute("aria-expanded", "false")
  button.addEventListener("click", () => {
    detail.hidden = !detail.hidden
    button.setAttribute("aria-expanded", String(!detail.hidden))
  })
}

// Export only the rendered fields. Keep valid numerics numeric and prevent
// spreadsheet evaluation of free text such as public profile names.
function csvCell(value) {
  const text = value.trim()
  const numeric = /^[+-]?\d+(?:\.\d+)?$/.test(text)
  const prefix = !numeric && /^[=+@-]/.test(text) ? "'" : ""
  return '"' + prefix + text.replaceAll('"', '""') + '"'
}

function people(cell) {
  const roles = Array.from(cell.children).filter(child => child.tagName === "DIV")
  return roles.length ? roles.map(role => role.textContent).join(" | ") : cell.textContent
}

function exportTable() {
  const rows = [["PR", "Contributors", "Revision", "Base", "Candidate", "Delta vs base", "Configuration", "Valid cases"]]
  for (const row of table.querySelectorAll("tbody tr:not(.detail)")) {
    const [pr, credit, base, candidate, change] = row.cells
    const [revision, config, valid] = row.nextElementSibling.querySelectorAll("code")
    const numbers = Array.from(pr.querySelectorAll("a"), a => a.textContent).join(", ")
    rows.push([numbers, people(credit), revision.textContent, base.textContent,
               candidate.textContent, change.textContent, config.textContent, valid.textContent])
  }
  const csv = rows.map(row => row.map(csvCell).join(",")).join("\r\n")
  const url = URL.createObjectURL(new Blob(["\uFEFF", csv], {type: "text/csv;charset=utf-8"}))
  const link = document.createElement("a")
  link.href = url
  link.download = "hack-af-promotions.csv"
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

if (table) {
  download.addEventListener("click", exportTable)
  download.hidden = false
}
help.addEventListener("click", () => guide.showModal())
help.hidden = false
document.body.classList.add("enhanced")
