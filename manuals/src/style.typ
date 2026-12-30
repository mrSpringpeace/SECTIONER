// The common dress of the SECTIONER manuals and the calls that take names and numbers
// from the program (tools/build_manuals.py). Nothing here is text of a manual.

#let facts = json("/build/manuals/facts.json")
#let ink = rgb("#1b1b1b")
#let accent = rgb("#1f3f66")
#let rule = rgb("#b9c2cc")

// --- names from the program ------------------------------------------------------
#let ui(name) = {
  if name not in facts.labels { panic("the program has no text " + name) }
  text(weight: "bold", name)
}
#let path(..names) = names.pos().map(ui).join([#h(0.25em)›#h(0.25em)])
#let kbd(name) = box(stroke: 0.5pt + rule, inset: (x: 3pt), outset: (y: 2pt), radius: 2pt, text(size: 0.85em, name))

// --- numbers from a run ----------------------------------------------------------
#let shown(number, digits) = {
  let text = str(calc.round(calc.abs(number), digits: digits))
  if digits > 0 {
    if not text.contains(".") { text = text + "." }
    while text.split(".").at(1).len() < digits { text = text + "0" }
  }
  let whole = text.split(".").at(0)
  if whole.len() > 4 {
    let groups = ()
    while whole.len() > 3 {
      groups.insert(0, whole.slice(whole.len() - 3))
      whole = whole.slice(0, whole.len() - 3)
    }
    whole = (whole, ..groups).join("\u{202f}")
  }
  let sign = if calc.round(number, digits: digits) < 0 { "−" } else { "" }
  box(sign + whole + if digits > 0 { "." + text.split(".").at(1) } else { "" })
}
#let number(run, key) = {
  let entry = facts.runs.at(run).at(key, default: none)
  if entry == none { panic(run + " has no number " + key) }
  entry
}
#let val(run, key, digits: 0, unit: "", scale: 1.0) = {
  shown(number(run, key) * scale, digits)
  if unit != "" { "\u{a0}" + unit }
}

// --- blocks ----------------------------------------------------------------------
#let remark(title, body) = block(
  width: 100%, inset: (left: 10pt, y: 2pt), stroke: (left: 1.5pt + rule), spacing: 1.2em,
  text(size: 0.95em)[*#title* #body],
)
#let note(body) = remark("Note.", body)
#let caution(body) = remark("Caution.", body)
#let validity(body) = remark("Validity.", body)
#let task(question, steps: none, result: none, why: none, limits: none) = {
  block(width: 100%, inset: 9pt, fill: rgb("#f1f4f8"), spacing: 1.2em, question)
  set par(first-line-indent: 0pt)
  for (name, body) in (("Input.", steps), ("Result.", result), ("By hand.", why), ("What to take from it.", limits)) {
    if body != none { block(spacing: 0.9em)[*#name* #body] }
  }
}

#let picture(name, caption, width: 100%) = figure(
  box(stroke: 0.5pt + rule, image("/build/manuals/" + name + ".png", width: width)), caption: caption,
)
#let marked(name, caption, marks) = figure(
  box(stroke: 0.5pt + rule, {
    image("/build/manuals/" + name + ".png", width: 100%)
    for (index, mark) in marks.enumerate() {
      place(top + left, dx: mark.at(0) * 100%, dy: mark.at(1) * 100%,
        circle(radius: 6.5pt, fill: accent, stroke: 1pt + white, inset: 0pt,
          align(center + horizon, text(fill: white, size: 8pt, weight: "bold", str(index + 1)))))
    }
  }),
  caption: caption,
)
#let data-table(columns: auto, align: left, ..cells) = table(
  columns: columns, align: align, stroke: none, inset: (x: 5pt, y: 4pt),
  table.hline(y: 0, stroke: 0.8pt), table.hline(y: 1, stroke: 0.4pt), ..cells,
  table.hline(stroke: 0.8pt),
)

// --- the document ----------------------------------------------------------------
#let manual(title: "", subtitle: "", depth: 2, body) = {
  let version = sys.inputs.version
  set document(title: "SECTIONER – " + title, author: "SECTIONER")
  set text(font: "Libertinus Serif", size: 10.5pt, lang: "en", fill: ink, hyphenate: true)
  set par(justify: true, leading: 0.68em, spacing: 0.68em, first-line-indent: 1.4em)
  set heading(numbering: "1.1")
  set math.equation(numbering: "(1)", supplement: none)
  show enum: set block(above: 1em, below: 1em)
  show list: set block(above: 1em, below: 1em)
  show ref: it => {
    let element = it.element
    if element == none or element.func() != math.equation { return it }
    link(element.location(), text(fill: ink, box[Eq. #numbering("(1)", ..counter(math.equation).at(element.location()))]))
  }
  // a number and its unit stay on one line
  show regex("[0-9]+(\\.[0-9]+)? (%|mm|mm²|mm³|mm⁴|mm⁶|MPa|°)( |[.,;)]|$)"): it => box(it)
  set enum(spacing: 0.7em, indent: 0.4em)
  set list(spacing: 0.6em, indent: 0.4em, marker: "–")
  set terms(spacing: 0.8em, separator: [. ])
  set figure(gap: 0.8em, placement: none)
  show figure: set block(above: 1.4em, below: 1.4em)
  show figure.caption: it => block(width: 92%, text(size: 0.9em)[*#it.supplement #context it.counter.display(it.numbering).* #it.body])
  show figure.where(kind: table): set figure.caption(position: top)
  show figure.where(kind: table): set block(breakable: false)
  show table: set par(justify: false, first-line-indent: 0pt)
  show table: set text(size: 0.9em)
  show heading: set text(fill: accent, hyphenate: false)
  show heading: set par(justify: false)
  show heading.where(level: 1): it => block(above: 2.2em, below: 1em, sticky: true, text(size: 15pt, it))
  show heading.where(level: 2): it => block(above: 1.9em, below: 0.9em, sticky: true, text(size: 13pt, it))
  show link: set text(fill: accent)
  show raw: set text(font: "DejaVu Sans Mono", size: 8.5pt)
  show raw.where(block: true): it => block(width: 100%, inset: 8pt, fill: rgb("#f4f5f7"), it)

  // title page
  page(margin: (x: 28mm, y: 40mm), header: none, footer: none, {
    set par(first-line-indent: 0pt, justify: false)
    grid(columns: (auto, auto), column-gutter: 5mm, align: horizon,
      image("/sectioner/data/icon.png", width: 17mm),
      text(size: 21pt, weight: "bold", fill: accent, tracking: 0.04em)[SECTIONER])
    v(42mm)
    text(size: 30pt, weight: "bold", fill: accent, hyphenate: false, title)
    v(4mm)
    text(size: 14pt, subtitle)
    v(1fr)
    line(length: 100%, stroke: 0.6pt + rule)
    [Program version #version. The numbers of the examples and the names of the fields are taken from this version.]
    v(2mm)
    text(size: 0.9em)[SECTIONER is an engineering aid provided as is, without any warranty. Verify every result with an independent method before you use it.]
  })
  set page(
    paper: "a4", margin: (inside: 27mm, outside: 23mm, top: 27mm, bottom: 25mm),
    header: context {
      set text(size: 9pt, fill: rgb("#5a6470"))
      grid(columns: (1fr, auto), [SECTIONER #version], title)
      v(-4pt)
      line(length: 100%, stroke: 0.4pt + rule)
    },
    footer: context align(center, text(size: 9pt, counter(page).display())),
  )
  counter(page).update(1)
  show outline.entry.where(level: 1): set block(above: 1.1em)
  show outline.entry.where(level: 1): set text(weight: "bold")
  outline(title: "Contents", depth: depth, indent: auto)
  pagebreak()
  body
}
