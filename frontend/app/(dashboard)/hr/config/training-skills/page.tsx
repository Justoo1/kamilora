"use client";

import { CatalogManager } from "@/components/hr/CatalogManager";
import {
  createTrainingSkill,
  deleteTrainingSkill,
  getTrainingSkills,
  updateTrainingSkill,
} from "@/lib/hr";
import { queryKeys } from "@/lib/query-keys";

export default function TrainingSkillsPage() {
  return (
    <CatalogManager
      title="Training Skills"
      singular="Skill"
      queryKey={queryKeys.hr.trainingSkills()}
      queryFn={getTrainingSkills}
      create={createTrainingSkill}
      update={updateTrainingSkill}
      remove={deleteTrainingSkill}
    />
  );
}
