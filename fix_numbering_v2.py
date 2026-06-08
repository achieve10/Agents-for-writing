"""Fix numbering issues in chapter_draft.md - v2."""
import re
from pathlib import Path


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def fix_ch2_subsections(text: str) -> str:
    """Convert ### 2.2.x and ### 2.3.x to bold paragraphs."""
    lines = text.split('\n')
    result = []
    in_ch2 = False

    for line in lines:
        stripped = line.strip()

        # Detect Chapter 2 start
        if re.match(r'^##\s+2\.1\s+', stripped):
            in_ch2 = True
        # Detect Chapter 3 start
        elif re.match(r'^##\s+3\.1\s+', stripped):
            in_ch2 = False

        if in_ch2:
            # Convert ### 2.2.x and ### 2.3.x to bold
            m = re.match(r'^###\s+2\.[23]\.\d+\s+(.*)', stripped)
            if m:
                result.append(f"**{m.group(1).strip()}**")
                continue

        result.append(line)

    return '\n'.join(result)


def fix_ch4_duplicates(text: str) -> str:
    """Remove duplicate Chapter 4 sections."""
    lines = text.split('\n')
    result = []
    seen_4x = set()
    in_duplicate = False

    for line in lines:
        stripped = line.strip()

        # Detect ## 4.x headers
        m = re.match(r'^##\s+4\.(\d+)\s+(.*)', stripped)
        if m:
            sec_num = m.group(1)
            if sec_num in seen_4x:
                in_duplicate = True
                continue
            else:
                seen_4x.add(sec_num)
                in_duplicate = False

        # Skip content under duplicate sections
        if in_duplicate:
            if stripped.startswith('## ') or stripped.startswith('# '):
                in_duplicate = False
            else:
                continue

        result.append(line)

    return '\n'.join(result)


def fix_ch5_numbering(text: str) -> str:
    """Renumber Chapter 5 sections to 5.1-5.6."""
    lines = text.split('\n')
    result = []
    in_ch5 = False
    next_num = 1

    for line in lines:
        stripped = line.strip()

        # Detect Chapter 5 start
        if re.match(r'^##\s+5\.\d+\s+', stripped) or '实验总结' in stripped:
            in_ch5 = True

        # Detect Chapter 6 start
        if re.match(r'^##\s+6\.\d+\s+', stripped):
            in_ch5 = False

        if in_ch5:
            # Renumber ## X.Y headers to ## 5.Y
            m = re.match(r'^##\s+\d+\.(\d+)\s+(.*)', stripped)
            if m:
                title = m.group(2).strip()
                # Skip if already correct
                if not re.match(r'^##\s+5\.' + str(next_num) + r'\s+', stripped):
                    new_line = f"## 5.{next_num} {title}"
                    result.append(new_line)
                    next_num += 1
                    continue

            # Convert ### X.Y.Z to ### 5.Y.Z
            m = re.match(r'^###\s+\d+\.(\d+)\.(\d+)\s+(.*)', stripped)
            if m:
                title = m.group(3).strip()
                new_line = f"### 5.{next_num-1}.{m.group(2)} {title}"
                result.append(new_line)
                continue

        result.append(line)

    return '\n'.join(result)


def fix_5_6_summary(text: str) -> str:
    """Rename 5.5.6 本节小结 to 5.6 本章小结."""
    text = re.sub(
        r'(?m)^###\s+5\.5\.6\s+本节小结',
        '## 5.6 本章小结',
        text
    )
    # Also fix any other 本节小结 in Chapter 5
    text = re.sub(
        r'(?m)^###\s+5\.\d+\.\d+\s+本节小结.*$',
        '',
        text
    )
    return text


def main():
    draft_path = Path("E:/lunwen/write/_agent_workflow/drafts/chapter_draft.md")
    output_path = Path("E:/lunwen/write/_agent_workflow/drafts/chapter_draft_fixed.md")

    text = read_text(draft_path)
    print(f"Original: {len(text)} chars, {len(text.splitlines())} lines")

    # Fix 1: Chapter 2 sub-sub-sections
    text = fix_ch2_subsections(text)
    ch2_sub = len(re.findall(r'^###\s+2\.[23]\.\d+', text, re.MULTILINE))
    print(f"After Ch2 fix: {ch2_sub} sub-sub-sections remaining")

    # Fix 2: Chapter 4 duplicates
    text = fix_ch4_duplicates(text)
    ch4_dup = len(re.findall(r'^##\s+4\.1\s+', text, re.MULTILINE))
    print(f"After Ch4 fix: {ch4_dup} duplicate 4.1 headers")

    # Fix 3: Chapter 5 numbering
    text = fix_ch5_numbering(text)
    ch5_secs = re.findall(r'^##\s+5\.\d+\s+.*$', text, re.MULTILINE)
    print(f"After Ch5 fix: {len(ch5_secs)} sections in Ch5")
    for s in ch5_secs:
        print(f"  {s}")

    # Fix 4: 5.6 本章小结
    text = fix_5_6_summary(text)

    # Clean up
    text = re.sub(r'\n{3,}', '\n\n', text)

    write_text(output_path, text)
    print(f"\nOutput: {len(text)} chars, {len(text.splitlines())} lines")


if __name__ == "__main__":
    main()
