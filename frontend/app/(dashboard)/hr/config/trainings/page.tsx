"use client";

import { CatalogManager } from "@/components/hr/CatalogManager";
import {
  createTraining,
  deleteTraining,
  getTrainingsList,
  updateTraining,
} from "@/lib/hr";
import { queryKeys } from "@/lib/query-keys";

export default function TrainingsPage() {
  return (
    <CatalogManager
      title="Trainings"
      singular="Training"
      queryKey={queryKeys.hr.trainings()}
      queryFn={getTrainingsList}
      create={createTraining}
      update={updateTraining}
      remove={deleteTraining}
    />
  );
}
