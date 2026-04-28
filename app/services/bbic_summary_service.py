from __future__ import annotations

import re


class BBICSummaryService:
    prompt_version = "bbic_v1"
    model_name = "bbic_stub_v1"

    SECTION_ORDER = [
        "Barnets situation / aktuell information",
        "Halsa",
        "Skola/forskola",
        "Kanslor och beteende",
        "Familj och relationer",
        "Risker eller oro",
        "Styrkor och skyddsfaktorer",
        "Behov av uppfoljning",
        "Oklart / behover kontrolleras",
    ]

    SECTION_KEYWORDS = {
        "Halsa": ["halsa", "feber", "sjuk", "medicin", "vard", "lakare", "sovn", "aptit"],
        "Skola/forskola": ["skola", "forskola", "larare", "lektion", "narvaro", "franvaro", "hemlaxa"],
        "Kanslor och beteende": ["arg", "ledsen", "orolig", "glad", "utbrott", "beteende", "konflikt"],
        "Familj och relationer": ["mamma", "pappa", "syskon", "familj", "kontakt", "relation"],
        "Risker eller oro": ["risk", "oro", "farlig", "vald", "hot", "skada", "missbruk"],
        "Styrkor och skyddsfaktorer": ["styrka", "fungerar", "trygg", "stabil", "positiv", "skydd"],
        "Behov av uppfoljning": ["uppfoljning", "behover", "fortsatt", "planera", "aterkoppling"],
    }

    def build_prompt_template(self) -> str:
        headings = "\n".join(f"- {heading}" for heading in self.SECTION_ORDER)
        return (
            "Du ar ett stod for socialt arbete. Skapa endast ett AI-genererat granskningsutkast.\n"
            "Regler:\n"
            "1. Anvand endast information som finns i transkriberingen.\n"
            "2. Hitta inte pa nya fakta.\n"
            "3. Formulera inte beslut eller rekommendationer som fakta.\n"
            "4. Om uppgift saknas, skriv att uppgift saknas.\n"
            "5. Strukturera svaret under dessa rubriker:\n"
            f"{headings}\n"
        )

    def summarize(self, clean_text: str) -> dict:
        normalized = (clean_text or "").strip()
        sections = {heading: [] for heading in self.SECTION_ORDER}

        if normalized:
            sentences = self._split_sentences(normalized)
            for sentence in sentences:
                assigned = False
                lowered = sentence.lower()

                for heading, keywords in self.SECTION_KEYWORDS.items():
                    if any(keyword in lowered for keyword in keywords):
                        sections[heading].append(sentence)
                        assigned = True
                        break

                if not assigned:
                    sections["Barnets situation / aktuell information"].append(sentence)
        else:
            sections["Oklart / behover kontrolleras"].append("Ingen transkriberad text tillganglig.")

        summary_text = self._render_summary(sections)
        return {
            "summary_text": summary_text,
            "prompt_version": self.prompt_version,
            "model_name": self.model_name,
            "prompt_template": self.build_prompt_template(),
        }

    def _split_sentences(self, text: str) -> list[str]:
        parts = re.split(r"(?<=[.!?])\s+", text)
        cleaned = [part.strip() for part in parts if part and part.strip()]
        return cleaned

    def _render_summary(self, sections: dict[str, list[str]]) -> str:
        lines = [
            "AI-genererat utkast - maste granskas manuellt.",
            "Detta ar en strukturerad sammanstallning och far inte anvandas som beslut.",
            "",
        ]

        for heading in self.SECTION_ORDER:
            lines.append(f"{heading}:")
            values = sections.get(heading) or []
            if values:
                for value in values:
                    lines.append(f"- {value}")
            else:
                lines.append("- Uppgift saknas i transkriberingen.")
            lines.append("")

        return "\n".join(lines).strip()
