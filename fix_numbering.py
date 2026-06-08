"""Fix numbering issues in chapter_draft.md."""
import re
from pathlib import Path


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def remove_ch2_subsections(text: str) -> str:
    """Remove sub-sub-sections under Chapter 2 (2.2.x, 2.3.x)."""
    lines = text.split('\n')
    result = []
    in_ch2 = False
    skip_sub = False

    for line in lines:
        stripped = line.strip()

        # Detect Chapter 2 start/end
        if re.match(r'^#\s+第二章', stripped):
            in_ch2 = True
        elif re.match(r'^#\s+第三章', stripped):
            in_ch2 = False

        if in_ch2:
            # Convert ### 2.2.x and ### 2.3.x to bold paragraphs
            m = re.match(r'^###\s+2\.[23]\.\d+\s+(.*)', stripped)
            if m:
                result.append(f"**{m.group(1).strip()}**")
                continue

        result.append(line)

    return '\n'.join(result)


def remove_duplicate_ch4(text: str) -> str:
    """Remove duplicate Chapter 4 sections (keep first occurrence)."""
    lines = text.split('\n')
    result = []
    seen_4x = set()
    in_duplicate = False

    for line in lines:
        stripped = line.strip()

        # Detect duplicate ## 4.x headers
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
    """Fix Chapter 5 numbering: renumber sections to 5.1-5.6."""
    lines = text.split('\n')
    result = []
    in_ch5 = False
    section_map = {}
    next_num = 1

    for line in lines:
        stripped = line.strip()

        # Detect Chapter 5 start/end
        if re.match(r'^#\s+第五章', stripped):
            in_ch5 = True
            next_num = 1
        elif re.match(r'^#\s+第六章', stripped):
            in_ch5 = False

        if in_ch5:
            # Renumber ## X.Y headers to ## 5.Y
            m = re.match(r'^##\s+(\d+)\.(\d+)\s+(.*)', stripped)
            if m:
                old_num = m.group(1)
                title = m.group(3).strip()
                new_line = f"## 5.{next_num} {title}"
                result.append(new_line)
                next_num += 1
                continue

            # Renumber ### X.Y.Z headers to ### 5.Y.Z
            m = re.match(r'^###\s+(\d+)\.(\d+)\.(\d+)\s+(.*)', stripped)
            if m:
                title = m.group(4).strip()
                # Keep under current section
                new_line = f"### 5.{next_num-1}.{m.group(3)} {title}"
                result.append(new_line)
                continue

        result.append(line)

    return '\n'.join(result)


def fix_5_6_summary(text: str) -> str:
    """Fix 5.6 本章小结: rename 5.5.6 本节小结 to 5.6 本章小结."""
    text = re.sub(
        r'(?m)^###\s+5\.5\.6\s+本节小结',
        '## 5.6 本章小结',
        text
    )
    return text


def main():
    draft_path = Path("E:/lunwen/write/_agent_workflow/drafts/chapter_draft.md")
    output_path = Path("E:/lunwen/write/_agent_workflow/drafts/chapter_draft_fixed.md")

    text = read_text(draft_path)
    print(f"Original: {len(text)} chars, {len(text.splitlines())} lines")

    # Fix 1: Remove Chapter 2 sub-sub-sections
    text = remove_ch2_subsections(text)
    print("Removed Chapter 2 sub-sub-sections")

    # Fix 2: Remove duplicate Chapter 4 sections
    text = remove_duplicate_ch4(text)
    print("Removed duplicate Chapter 4 sections")

    # Fix 3: Fix Chapter 5 numbering
    text = fix_ch5_numbering(text)
    print("Fixed Chapter 5 numbering")

    # Fix 4: Fix 5.6 本章小结
    text = fix_5_6_summary(text)
    print("Fixed 5.6 本章小结")

    # Clean up
    text = re.sub(r'\n{3,}', '\n\n', text)

    write_text(output_path, text)
    print(f"Output: {len(text)} chars, {len(text.splitlines())} lines")
    print(f"Saved to: {output_path}")

    # Verify
    ch2_sub = len(re.findall(r'^###\s+2\.[23]\.\d+', text, re.MULTILINE))
    ch4_dup = len(re.findall(r'^##\s+4\.1\s+', text, re.MULTILINE))
    ch5_secs = re.findall(r'^##\s+5\.\d+\s+', text, re.MULTILINE)
    print(f"\nVerification:")
    print(f"  Chapter 2 sub-sub-sections: {ch2_sub} (should be 0)")
    print(f"  Chapter 4 duplicates: {ch4_dup} (should be 1)")
    print(f"  Chapter 5 sections: {ch5_secs}")


if __name__ == "__main__":
    main()
