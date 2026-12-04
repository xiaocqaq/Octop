import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";
import { request } from "../../../api/request";
import RoleExpertMarket from "./RoleExpertMarket";

vi.mock("../../../api/request", () => ({ request: vi.fn() }));
const { translate } = vi.hoisted(() => ({ translate: (key: string) => key }));
vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: translate }) }));

const reviewer = {
  id: "role-dev",
  label: { zh: "开发专家", en: "Development Expert" },
  description: { zh: "检查代码问题", en: "Review changes" },
};
const writer = {
  id: "role-ops",
  label: { zh: "运营专家", en: "Operations Expert" },
  description: { zh: "撰写运营文案", en: "Write campaign copy" },
};

it("loads installable role templates and passes the original expert to the existing create flow", async () => {
  vi.mocked(request).mockResolvedValue([
    reviewer,
    writer,
    { ...reviewer, id: "default", label: { zh: "通用专家" } },
  ]);
  const onCreate = vi.fn();
  render(
    <RoleExpertMarket
      lang="zh"
      query=""
      installedExpertIds={new Set()}
      onCreate={onCreate}
    />,
  );
  await userEvent.click(await screen.findByText("开发专家"));
  expect(onCreate).toHaveBeenCalledWith(reviewer);
  expect(screen.getByText("运营专家")).toBeInTheDocument();
  expect(screen.queryByText("通用专家")).not.toBeInTheDocument();
});

it("searches both role names and descriptions", async () => {
  vi.mocked(request).mockResolvedValue([reviewer, writer]);
  render(
    <RoleExpertMarket
      lang="zh"
      query="运营"
      installedExpertIds={new Set()}
      onCreate={vi.fn()}
    />,
  );
  expect(await screen.findByText("运营专家")).toBeInTheDocument();
  expect(screen.queryByText("开发专家")).not.toBeInTheDocument();
});

it("allows retrying a failed local catalog read", async () => {
  vi.mocked(request)
    .mockRejectedValueOnce(new Error("offline"))
    .mockResolvedValue([reviewer]);
  render(
    <RoleExpertMarket
      lang="zh"
      query=""
      installedExpertIds={new Set()}
      onCreate={vi.fn()}
    />,
  );
  await userEvent.click(
    await screen.findByRole("button", { name: "common.retry" }),
  );
  expect(await screen.findByText("开发专家")).toBeInTheDocument();
});
