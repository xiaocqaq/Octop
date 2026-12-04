import { useEffect, useState } from "react";
import { Alert, Button, Spin } from "antd";
import { useTranslation } from "react-i18next";
import { request } from "../../../api/request";
import { apiErrorMessage } from "../../../utils/apiError";
import { ExpertCard, type ExpertSummary } from "./ExpertCard";
import styles from "../index.module.less";

export default function RoleExpertMarket({
  lang,
  query,
  scene = "",
  installedExpertIds,
  onCreate,
}: {
  lang: "zh" | "en";
  query: string;
  scene?: string;
  installedExpertIds: Set<string>;
  onCreate: (expert: ExpertSummary) => void;
}) {
  const { t } = useTranslation();
  const [items, setItems] = useState<ExpertSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError("");
    void request<ExpertSummary[]>("/experts")
      .then((rows) => {
        if (!cancelled)
          setItems(rows.filter((item) => item.id.startsWith("role-")));
      })
      .catch((err: unknown) => {
        if (!cancelled)
          setError(apiErrorMessage(err, t("experts.loadFailed"), t));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [attempt, t]);
  if (loading) return <Spin />;
  if (error)
    return (
      <Alert
        type="error"
        message={error}
        action={
          <Button onClick={() => setAttempt((value) => value + 1)}>
            {t("common.retry")}
          </Button>
        }
      />
    );
  const needle = query.trim().toLowerCase();
  const visible = items.filter(
    (item) =>
      (!scene ||
        Boolean(needle) ||
        item.scene?.toLowerCase() === scene.toLowerCase()) &&
      [
        item.id,
        ...Object.values(item.label),
        ...Object.values(item.description),
      ].some((value) => value?.toLowerCase().includes(needle)),
  );
  return (
    <>
      <p>{t("expertRoles.hint")}</p>
      <div className={styles.cardGrid}>
        {visible.map((expert) => (
          <ExpertCard
            key={expert.id}
            expert={expert}
            lang={lang}
            isInstalled={installedExpertIds.has(expert.id)}
            onCreate={onCreate}
          />
        ))}
      </div>
      {visible.length === 0 && <p>{t("experts.filterEmpty")}</p>}
    </>
  );
}
