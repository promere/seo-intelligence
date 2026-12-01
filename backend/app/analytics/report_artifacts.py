"""Dependency-free report formatting with a local Edge PDF renderer."""

from html import escape
from io import BytesIO
from pathlib import Path
import os
import re
import shutil
import subprocess
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile

from app.core.config import PROJECT_ROOT, settings
from sqlalchemy.engine import make_url

def artifact_directory():
    database=make_url(settings.database_url).database
    return Path(database).with_suffix(".artifacts")
FORMATS = {"interactive":(".html","text/html"),"printable":(".html","text/html"),
           "pdf":(".pdf","application/pdf"),"xlsx":(".xlsx","application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}
FIELDS = ("clicks","impressions","ctr","position")
XML = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
OFFICE = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
PKG = 'http://schemas.openxmlformats.org/package/2006'


def clean(value):
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff]", "", str(value))


def rows(report):
    metadata=[["Report",report["title"]],["Generated",report["created"]],
              ["Reporting dates",report["start"],report["end"]],["Comparison dates",report["prior"],report["prior_end"]]]
    metadata.extend(["Limitation",value] for value in report["limitations"])
    organic=[["Project","Property","Freshness","Covered days","Requested days",*FIELDS]]
    coverage=[["Website","Evidence","Value"]]
    priorities=[["Website","Target","Category","Source","Evidence","Suggested investigation"]]
    sections=[["Website","Section","Evidence"]]
    for project in report["projects"]:
        item=project["organic"]
        name=project["name"]
        organic.append([name,project["property"],project.get("freshness"),item["coverage"]["days"],item["coverage"]["requested"],
                        *(item["metrics"].get(key) for key in FIELDS)])
        coverage.extend([[name,"Search comparison coverage",item["comparison"]["coverage"]],
                         [name,"Crawl coverage",project.get("technical",{}).get("coverage") if project.get("technical") else None],
                         [name,"Inspection coverage",project.get("indexing",{}).get("coverage") if project.get("indexing") else None]])
        priorities.extend([name,p["target"],p["family"],f["source"],f["quality"],f["reason"]]
                          for p in project["priorities"] for f in p["findings"])
        for key in ("technical","indexing","content","optimization","keyword_trends","page_trends","group_trends","topics","objectives","configuration"):
            if project.get(key) is not None:
                sections.append([name,key,str(project[key])[:30000]])
    return {"Overview":metadata,"Organic performance":organic,"Coverage":coverage,"Priorities":priorities,"Evidence":sections}


def html_report(report, interactive=False):
    def text(value):
        return escape(clean(value)) if value is not None else "Unavailable"
    def table(data):
        return "<table><thead><tr>"+"".join(f"<th>{text(value)}</th>" for value in data[0])+"</tr></thead><tbody>" + "".join(
            "<tr>"+"".join(f"<td>{text(value)}</td>" for value in line)+"</tr>" for line in data[1:])+"</tbody></table>"
    style="""body{font:14px system-ui;color:#17273a;margin:36px;max-width:1200px}h1,h2{color:#133654}
    table{border-collapse:collapse;width:100%;margin:12px 0 24px}th,td{border:1px solid #cbd5e1;padding:7px;text-align:left;overflow-wrap:anywhere}
    th{background:#e5eef7}tr:nth-child(even){background:#f5f8fc}details{margin:16px 0}summary{font-weight:bold;cursor:pointer}
    .bar{background:#286783;display:inline-block;height:12px}.chart{max-width:560px}nav a{margin-right:1em}
    @media print{body{margin:0}nav{display:none}tr{break-inside:avoid}thead{display:table-header-group}h2{break-after:avoid}}
    """
    out=['<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">',
         '<title>'+text(report["title"])+'</title><style>'+style+'</style><h1>'+text(report["title"])+'</h1>',
         '<p>Generated '+text(report["created"])+' · Period '+text(report["start"])+' to '+text(report["end"])+
         ' · Comparison '+text(report["prior"])+' to '+text(report["prior_end"])+'</p>']
    if interactive:
        out.append("<nav>"+"".join(f'<a href="#section-{index}">{text(name)}</a>' for index,name in enumerate(rows(report)))+"</nav>")
    for project in report["projects"]:
        week=project["organic"]["context"]
        values=[line["metrics"].get("clicks") for line in week]
        if any(value is not None for value in values):
            maximum=max(1,*(value or 0 for value in values))
            out.append(f'<h2>{text(project["name"])} · Weekly clicks</h2><div class="chart">')
            for line,value in zip(week,values):
                width=round(100*(value or 0)/maximum)
                out.append(f'<div>{text(line["end"])} · {text(value)}<br><span class="bar" style="width:{width}%"></span></div>')
            out.append("</div>")
    for index,(name,data) in enumerate(rows(report).items()):
        if interactive:
            out.append(f'<details id="section-{index}" open><summary>{text(name)}</summary>{table(data)}</details>')
        else:
            out.append(f"<h2>{text(name)}</h2>{table(data)}")
    return ("".join(out)+"</html>").encode("utf-8")


STYLES = f"""<styleSheet xmlns="{XML}"><fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><color rgb="FFFFFFFF"/><sz val="11"/><name val="Calibri"/></font></fonts>
<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FF15516E"/><bgColor indexed="64"/></patternFill></fill></fills>
<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders><cellStyleXfs count="1"><xf/></cellStyleXfs>
<cellXfs count="3"><xf fontId="0" fillId="0" borderId="0" xfId="0"/><xf fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/><xf numFmtId="10" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/></cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>"""


def workbook(report):
    sections=rows(report)
    out=BytesIO()
    with ZipFile(out,"w",compression=ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml",f'<Types xmlns="{PKG}/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'+ "".join(
            f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' for i in range(1,len(sections)+1))+'</Types>')
        archive.writestr("_rels/.rels",f'<Relationships xmlns="{PKG}/relationships"><Relationship Id="rId1" Type="{OFFICE}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        archive.writestr("xl/_rels/workbook.xml.rels",f'<Relationships xmlns="{PKG}/relationships">'+"".join(
            f'<Relationship Id="rId{i}" Type="{OFFICE}/worksheet" Target="worksheets/sheet{i}.xml"/>' for i in range(1,len(sections)+1))+
            f'<Relationship Id="rId{len(sections)+1}" Type="{OFFICE}/styles" Target="styles.xml"/></Relationships>')
        archive.writestr("xl/workbook.xml",f'<workbook xmlns="{XML}" xmlns:r="{OFFICE}"><sheets>'+"".join(
            f'<sheet name="{escape(name)}" sheetId="{i}" r:id="rId{i}"/>' for i,name in enumerate(sections,1))+'</sheets></workbook>')
        archive.writestr("xl/styles.xml",STYLES)
        for index,(name,data) in enumerate(sections.items(),1):
            body=[]
            for line,record in enumerate(data,1):
                cells=[]
                for column,value in enumerate(record):
                    ref=chr(65+column)+str(line)
                    style=1 if line==1 else 2 if name=="Organic performance" and column==7 else 0
                    if isinstance(value,(int,float)) and not isinstance(value,bool):
                        cells.append(f'<c r="{ref}" s="{style}"><v>{value}</v></c>')
                    elif value is not None:
                        # Explicit inline strings cannot execute spreadsheet formulas.
                        cells.append(f'<c r="{ref}" s="{style}" t="inlineStr"><is><t xml:space="preserve">{escape(clean(value)[:30000])}</t></is></c>')
                body.append(f'<row r="{line}">{"".join(cells)}</row>')
            archive.writestr(f"xl/worksheets/sheet{index}.xml",f'<worksheet xmlns="{XML}"><sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews><cols><col min="1" max="1" width="25" customWidth="1"/><col min="2" max="12" width="32" customWidth="1"/></cols><sheetData>{"".join(body)}</sheetData></worksheet>')
    return out.getvalue()


def pdf_report(report):
    node=shutil.which("node.exe") or shutil.which("node")
    if not node:
        raise RuntimeError("Node and Microsoft Edge are required for PDF export.")
    with tempfile.TemporaryDirectory(prefix="seo-print-") as directory:
        source=Path(directory)/"report.html"
        target=Path(directory)/"report.pdf"
        source.write_bytes(html_report(report))
        subprocess.run([node,str(PROJECT_ROOT/"frontend"/"report-pdf.mjs"),str(source),str(target)],
                       cwd=PROJECT_ROOT/"frontend",check=True,timeout=45,capture_output=True,
                       env={k:v for k,v in os.environ.items() if not k.upper().startswith(("GSC_","GOOGLE_","SEO_ALERT_"))},
                       **({"creationflags":subprocess.CREATE_NO_WINDOW} if hasattr(subprocess,"CREATE_NO_WINDOW") else {}))
        return target.read_bytes()


def render(report, format):
    if format=="pdf":
        return pdf_report(report)
    if format=="xlsx":
        return workbook(report)
    return html_report(report,interactive=format=="interactive")


def artifact_path(identifier, format):
    if not re.fullmatch(r"[0-9a-f]{64}",identifier):
        raise ValueError("Invalid artifact identifier.")
    return artifact_directory()/(identifier+FORMATS[format][0])
