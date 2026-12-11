"""Model-facing catalog over the existing R, Skill, and literature interfaces."""
from ..literature import DATABASE_NAMES


class ScientificEnvironment:
    def __init__(self, runtime, skills):
        self.runtime, self.skills = runtime, skills

    def catalog(self, tools, *, include_packages=False):
        by_name = {tool["name"]: tool for tool in tools}
        scientific_tools = [name for name in ("inspect_design", "compare_yield") if name in by_name]
        catalog = {"agent_tools": list(by_name), "scientific_tools": scientific_tools}
        if "execute_r" in by_name:
            permission = ("Per-cell local approval required." if self.runtime.mode == "reviewed"
                          else "Available in the isolated R session.")
            catalog["r_packages"] = dict(access="execute_r", status="available", permission=permission,
                                         description="Local R inventory via intent=environment. "
                                                     "installed.packages lists packages and versions, "
                                                     "packageDescription reads metadata, getNamespaceExports lists "
                                                     "exports, and vignette lists installed tutorials.")
            if include_packages:
                packages = sorted(getattr(self.runtime, "software_libraries", ()), key=lambda item: item["name"])
                if packages:
                    catalog["r_packages"]["installed"] = {item["name"]: item["version"] for item in packages}
                else:
                    catalog["r_packages"]["index_status"] = "startup_inventory_unavailable"
            if "read_r_documentation" in by_name:
                catalog["documentation"] = dict(access="read_r_documentation", status="available",
                                                permission=permission,
                                                description="Installed help text by package and topic.")
            catalog["know_how"] = [key for key in ("r_packages", "documentation") if key in catalog]
            catalog["data_resources"] = {"study": {"bindings": ["obj", "design"], "access": "execute_r"}}
        elif scientific_tools:
            catalog["data_resources"] = {"study": {"scope": "trusted metadata", "access": scientific_tools}}
        if "load_skill" in by_name and self.skills is not None and self.skills.index:
            catalog["skills"] = dict(index="skill_index", access=["load_skill", "read_skill_resource"],
                                     status="available", permission="Local indexed text only.")
            catalog.setdefault("know_how", []).append("skill_index")
        if "search_literature" in by_name:
            databases = by_name["search_literature"]["input_schema"]["properties"]["database"]["enum"]
            catalog["external_services"] = [
                dict(name=DATABASE_NAMES[key], access="search_literature", database=key, status="enabled",
                     description="Published bibliographic records and abstracts.",
                     permission="Public search terms only. Service reachability is checked on use.")
                for key in databases]
            catalog.setdefault("data_resources", {})["literature"] = "external_services"
        return catalog
