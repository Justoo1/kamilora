"use client";

import { CatalogManager } from "@/components/hr/CatalogManager";
import {
  createCurriculumSkill,
  deleteCurriculumSkill,
  getCurriculumSkills,
  updateCurriculumSkill,
} from "@/lib/hr";
import { queryKeys } from "@/lib/query-keys";

export default function CurriculumSkillsPage() {
  return (
    <CatalogManager
      title="Curriculum Skills"
      singular="Skill"
      queryKey={queryKeys.hr.curriculumSkills()}
      queryFn={getCurriculumSkills}
      create={createCurriculumSkill}
      update={updateCurriculumSkill}
      remove={deleteCurriculumSkill}
    />
  );
}
