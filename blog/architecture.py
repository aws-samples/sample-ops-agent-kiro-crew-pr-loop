#!/usr/bin/env python3
"""Render the post's architecture diagram (Figure 1).
Outputs (for the Word document and for upload to the blog CMS):
  blog/figures/figure-1-architecture.png  static diagram, 1240 px wide, with
                                          numbered step badges and a legend
  blog/figures/figure-2-loop.gif          only with --gif: the same layout, one
                                          step lit per frame (not used in the post,
                                          because autoplaying motion needs a pause
                                          control for WCAG 2.2.2)

Uses the `diagrams` library (official AWS Architecture Icons) with Graphviz, and
Pillow for the GIF. Every frame is rendered from the same graph with only edge
colors changed, so Graphviz places every node in the same spot.

Run from the repository root:

  uv run --with diagrams --with pillow python blog/architecture.py

AWS Ops Agent uses the official AWS DevOps Agent architecture icon
(blog/figures/icons/aws-ops-agent.png, from the AWS Architecture Icons package of
July 31, 2026). The private repository uses the AWS Git Repository
resource icon (blog/figures/icons/git-repository.png, rendered from the same
package's SVG), and Kiro Crew is a plain labeled box, so the figure uses only
AWS Architecture Icons and no third-party logo. All outbound traffic from the Crew host leaves through the NAT
gateway and the internet gateway. The Mermaid version is blog/architecture.mmd.
"""
import os
import sys
import tempfile
from typing import Optional, Set

from diagrams import Cluster, Diagram, Edge, Node
from diagrams.aws.compute import EC2Instance
from diagrams.aws.general import User
from diagrams.aws.management import CloudwatchLogs, SystemsManager
from diagrams.aws.network import InternetGateway, NATGateway
from diagrams.aws.security import IAMRole, KMS, SecretsManager
from diagrams.custom import Custom
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
FIGURES = os.path.join(HERE, "figures")
OPS_AGENT_ICON = os.path.join(FIGURES, "icons", "aws-ops-agent.png")
GIT_REPO_ICON = os.path.join(FIGURES, "icons", "git-repository.png")
PNG_OUT = os.path.join(FIGURES, "figure-1-architecture.png")
GIF_OUT = os.path.join(FIGURES, "figure-2-loop.gif")
WIDTH = 1240      # Figure 1
GIF_WIDTH = 1240  # Figure 1, full blog width
GIF_COLORS = 64
GIF_METHOD = Image.FASTOCTREE  # keeps the AWS orange; median cut maps it to red

SQUID_INK = "#232F3E"  # AWS dark blue
SMILE = "#FF9900"      # AWS orange
DIM = "#C8CCD0"
SUPPORT = "#7D8998"
FONT_PATHS = ["/System/Library/Fonts/Supplemental/Arial.ttf", "/Library/Fonts/Arial.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]

GRAPH = {"fontsize": "24", "fontname": "Helvetica", "pad": "0.5", "nodesep": "0.55",
         "ranksep": "1.1", "splines": "ortho", "dpi": "110", "newrank": "true", "forcelabels": "true"}
NODE = {"fontsize": "22", "fontname": "Helvetica", "imagepos": "tc"}
EDGE = {"fontsize": "22", "fontname": "Helvetica"}
CLUSTER = {"fontsize": "24", "fontname": "Helvetica Bold", "margin": "18"}

# Step badges: one filled circled digit per step, each used once in the diagram.
BADGE = {str(n): chr(0x2775 + n) for n in range(1, 10)}
# (active, badge, caption) for the GIF. "needs-human" is the side branch, which has no number.
FRAMES = [
    (None, None, "The self-fixing pull request loop"),
    ("1", "1", "You run demo.sh: the Crew GitHub App opens a pull request labeled crew"),
    ("2", "2", "Ops Agent reviews the pull request automatically (GitHub App webhook)"),
    ("3", "3", "BLOCK: inline comments and a failing commit status"),
    ("4", "4", "The poller (every 5 minutes) sees the trusted Ops Agent bot findings"),
    ("5", "5", "The fixer agent (separate user) checks its fix with Ops Agent; the poller pushes it"),
    ("6", "6", "Ops Agent re-reviews the delta"),
    ("7", "7", "The commit status passes"),
    ("8", "8", "A human reads the findings and approves"),
    ("9", "9", "The human merges to main"),
    ("needs-human", None, "Side branch: after 3 rounds or a fixer failure, label needs-human and stop"),
]


class Box(Node):
    """A labeled box with no icon (used for Kiro Crew, so the figure has no third-party logo)."""
    _icon = None
    _height = 1.6

    def __init__(self, label: str, **attrs):
        super().__init__(label, shape="box", style="rounded,filled", fillcolor="#F2F3F3", color=SQUID_INK,
                         penwidth="2", width="3.2", height="1.6", fixedsize="false", imagepos="mc",
                         labelloc="c", **attrs)


def icon(cls, label: str, *args):
    """A node whose height leaves room under the top-aligned icon for every 22 pt label line."""
    return cls(label, *args, height="%.2f" % (1.45 + 0.40 * (label.count("\n") + 1)))


def badged(steps: str, text: str) -> str:
    """Prefix an edge label with the circled badge of each step it carries.
    Lines end in \\l so they are left-justified next to the edge instead of centered over it."""
    return ("  " + " ".join(BADGE[s] for s in steps.split()) + "  " + text).replace("\n", "\\l  ") + "\\l"


def edge(steps: Set[str], label: str, active: Optional[str], support: bool = False,
         side: bool = False, **attrs) -> Edge:
    """An edge that is lit when the active step is in steps."""
    if support:
        return Edge(xlabel=label, color=SUPPORT, fontcolor=SUPPORT, style="dashed", penwidth="1.4",
                    fontsize="20", **attrs)
    style = "dashed" if side else "solid"
    if active is None:
        color, fontcolor = SQUID_INK, SQUID_INK
    elif active in steps:
        color, fontcolor = SMILE, "#C45500"
    else:
        color, fontcolor = DIM, DIM
    return Edge(xlabel=label, color=color, fontcolor=fontcolor, style=style, penwidth="2.4", fontsize="30",
                **attrs)


def render(path_no_ext: str, active: Optional[str]) -> str:
    # Left to right: the human, then GitHub, then the AWS Cloud. Every edge is written
    # left to right so Graphviz keeps the column order; edges whose data flows back to
    # GitHub use dir="back" so the arrowhead points left. Edge labels are only the step
    # badges; the numbered legend under the figure says what each step does.
    with Diagram("", filename=path_no_ext, outformat="png", show=False, direction="LR",
                 graph_attr=GRAPH, node_attr=NODE, edge_attr=EDGE):
        human = icon(User, "Operator and\nhuman approver")
        with Cluster("GitHub (outside AWS)", graph_attr=CLUSTER):
            repo = Custom("", GIT_REPO_ICON, xlabel="Private\nrepository", height="1.45")
            devops_app = icon(Custom, "AWS DevOps Agent\nGitHub App", OPS_AGENT_ICON)
        with Cluster("AWS Cloud", graph_attr=CLUSTER):
            with Cluster("Region", graph_attr=CLUSTER):
                # One label line keeps the node's center (where ortho edges attach) on the icon.
                ops_agent = icon(Custom, "AWS Ops Agent", OPS_AGENT_ICON)
                with Cluster("VPC", graph_attr={**CLUSTER, "labeljust": "r"}):
                    igw = icon(InternetGateway, "Internet\ngateway")
                    with Cluster("Public subnet", graph_attr=CLUSTER):
                        nat = icon(NATGateway, "NAT gateway")
                    with Cluster("Private subnet (no inbound rules)", graph_attr=CLUSTER):
                        kiro = Box("Kiro Crew\npoller (service user)\nfixer agent (crewagent:\nno instance metadata)")
                        host = icon(EC2Instance, "Amazon EC2\nCrew host")
                secrets = icon(SecretsManager, "Secrets Manager")
                kms = icon(KMS, "AWS KMS")
                logs = icon(CloudwatchLogs, "CloudWatch Logs")
                ssm = icon(SystemsManager, "Session Manager")
                role = icon(IAMRole, "IAM role")
        loop_out = {"4", "5", "needs-human"}
        human >> edge({"1"}, BADGE["1"], active) >> repo
        human >> edge({"8", "9"}, BADGE["8"] + " " + BADGE["9"], active) >> repo
        repo >> edge({"2", "6"}, "", active, minlen="0") >> devops_app
        devops_app >> edge({"2", "6"}, BADGE["2"] + " " + BADGE["6"], active) >> ops_agent
        repo << edge({"3", "7"}, BADGE["3"] + " " + BADGE["7"], active) << ops_agent
        # Every outbound call from the Crew host goes through the NAT gateway and
        # the internet gateway: GitHub, AWS Ops Agent, and the AWS service APIs.
        repo << edge(loop_out, BADGE["4"] + " " + BADGE["5"], active) << igw
        ops_agent << edge({"5"}, "", active, minlen="2") << igw
        igw << edge(loop_out, "", active) << nat
        nat << edge(loop_out, "", active) << kiro
        kiro << edge(set(), "", active, support=True, minlen="0") << host
        igw >> edge(set(), "", active, support=True) >> secrets
        secrets >> edge(set(), "", active, support=True) >> kms
        igw >> edge(set(), "", active, support=True) >> logs
        host << edge(set(), "", active, support=True) << ssm
        host << edge(set(), "", active, support=True) << role
    return path_no_ext + ".png"
LEGEND = [
    ("1", "demo.sh: the Crew GitHub App opens a pull request"),
    ("2", "Ops Agent code change risk analysis reviews the pull request"),
    ("3", "BLOCK: inline comments and a failing status"),
    ("4", "The poller (every 5 minutes) reads the Ops Agent bot findings"),
    ("5", "The agent checks its fix with Ops Agent; the poller pushes it"),
    ("6", "Ops Agent re-reviews the new commit"),
    ("7", "The commit status passes"),
    ("8", "A human reviews and approves"),
    ("9", "The human merges to main"),
    (None, "After 3 rounds or a fixer failure: label needs-human and stop"),
]
def with_legend(image: Image.Image) -> Image.Image:
    """Add a two-column numbered legend under the diagram."""
    rows = (len(LEGEND) + 1) // 2
    line = 40
    pad = 24
    height = pad * 2 + rows * line
    frame = Image.new("RGB", (image.width, image.height + height), "white")
    frame.paste(image, (0, 0))
    draw = ImageDraw.Draw(frame)
    draw.line([pad, image.height + 4, image.width - pad, image.height + 4], fill=DIM, width=2)
    col_w = (image.width - pad * 2) // 2
    for i, (num, text) in enumerate(LEGEND):
        col, row = divmod(i, rows)
        x = pad + col * col_w
        y = image.height + pad + row * line + line // 2
        if num:
            draw.ellipse([x, y - 14, x + 28, y + 14], fill=SQUID_INK)
            draw.text((x + 14, y), num, fill="white", font=font(18), anchor="mm")
        else:
            draw.rounded_rectangle([x, y - 14, x + 28, y + 14], radius=6, outline=SQUID_INK, width=2)
            draw.text((x + 14, y), "!", fill=SQUID_INK, font=font(18), anchor="mm")
        draw.text((x + 40, y), text, fill=SQUID_INK, font=font(19), anchor="lm")
    return frame
def font(size: int):
    for path in FONT_PATHS:
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def to_width(image: Image.Image, width: int = WIDTH) -> Image.Image:
    image = image.convert("RGB")
    height = round(image.height * width / image.width)
    return image.resize((width, height), Image.LANCZOS)


def with_caption(image: Image.Image, text: str, badge: Optional[str]) -> Image.Image:
    bar = 72
    frame = Image.new("RGB", (image.width, image.height + bar), "white")
    frame.paste(image, (0, 0))
    draw = ImageDraw.Draw(frame)
    draw.rectangle([0, image.height, image.width, image.height + bar], fill=SQUID_INK)
    x = 20
    middle = image.height + bar // 2
    if badge:
        draw.ellipse([x, middle - 20, x + 40, middle + 20], fill=SMILE)
        draw.text((x + 20, middle), badge, fill=SQUID_INK, font=font(26), anchor="mm")
        x += 56
    draw.text((x, middle), text, fill="white", font=font(26), anchor="lm")
    return frame


def main() -> None:
    os.makedirs(FIGURES, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        base = Image.open(render(os.path.join(tmp, "base"), None))
        with_legend(to_width(base)).save(PNG_OUT, optimize=True)
        print(PNG_OUT)
        if "--gif" not in sys.argv[1:]:
            return
        frames = []
        for index, (active, badge, caption) in enumerate(FRAMES):
            image = Image.open(render(os.path.join(tmp, "frame%02d" % index), active))
            if image.size != base.size:
                raise SystemExit("frame %s has a different layout (%s vs %s)" % (active, image.size, base.size))
            frames.append(with_caption(to_width(image, GIF_WIDTH), caption, badge))
    palette = [f.quantize(colors=GIF_COLORS, method=GIF_METHOD, dither=Image.NONE) for f in frames]
    durations = [2500] + [1800] * (len(palette) - 2) + [2500]
    palette[0].save(GIF_OUT, save_all=True, append_images=palette[1:], duration=durations,
                    loop=0, optimize=True, disposal=1)
    print(GIF_OUT)


if __name__ == "__main__":
    main()
