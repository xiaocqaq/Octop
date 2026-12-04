import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";
import { request } from "../../../api/request";
import { expertMarketApi } from "../../../api/modules/expertMarket";
import ExpertMarketTab from "./ExpertMarketTab";

vi.mock("../../../api/request", () => ({ request: vi.fn() }));
vi.mock("../../../api/modules/expertMarket", () => ({
  expertMarketApi: { list: vi.fn(), get: vi.fn() },
}));
vi.mock("../../../components/Markdown/LazyMarkdown", () => ({
  default: () => null,
}));
const { translate } = vi.hoisted(() => ({ translate: (key: string) => key }));
vi.mock("react-i18next", () => ({ useTranslation: () => ({ t: translate }) }));

const developer = {
  id: "role-dev",
  label: { zh: "开发专家" },
  description: { zh: "编码与重构" },
  scene: "engineering",
};
const designer = {
  id: "role-design",
  label: { zh: "设计专家" },
  description: { zh: "界面原型" },
  scene: "design",
};

function market() {
  const onRequestBuiltin = vi.fn();
  render(
    <ExpertMarketTab
      lang="zh"
      installedExpertIds={new Set()}
      onRequestBuiltin={onRequestBuiltin}
      onRequestCreate={vi.fn()}
      publishedExperts={[]}
      publishedLoading={false}
      onInstallPublished={vi.fn()}
      onPublishedChanged={vi.fn()}
    />,
  );
  return onRequestBuiltin;
}

beforeEach(() => {
  vi.mocked(request).mockResolvedValue([developer, designer]);
  vi.mocked(expertMarketApi.list).mockResolvedValue({
    items: [
      {
        id: "stock-assistant",
        slug: "stock-assistant",
        label: { zh: "股票助手" },
        description: {},
        featured: true,
      },
    ],
    scenes: ["engineering", "design"],
  });
});

it("shows comprehensive experts before remote cards in the default market and keeps creation working", async () => {
  const onCreate = market();
  const remote = await screen.findByText("股票助手");
  const role = screen.getByText("开发专家");
  expect(
    role.compareDocumentPosition(remote) & Node.DOCUMENT_POSITION_FOLLOWING,
  ).toBeTruthy();
  await userEvent.click(role);
  expect(onCreate).toHaveBeenCalledWith(developer);
  await userEvent.type(screen.getByRole("textbox"), "界面原型");
  expect(screen.getByText("设计专家")).toBeInTheDocument();
  expect(screen.queryByText("开发专家")).not.toBeInTheDocument();
});

it("filters comprehensive experts by the market scene", async () => {
  market();
  await userEvent.click(
    await screen.findByRole("button", { name: "experts.scenes.design" }),
  );
  await waitFor(() =>
    expect(screen.queryByText("开发专家")).not.toBeInTheDocument(),
  );
  expect(screen.getByText("设计专家")).toBeInTheDocument();
});

it("keeps local comprehensive experts available when the remote market fails", async () => {
  vi.mocked(expertMarketApi.list).mockRejectedValue(new Error("offline"));
  market();
  expect(await screen.findByText("开发专家")).toBeInTheDocument();
  expect(
    await screen.findByText("experts.marketLoadFailed"),
  ).toBeInTheDocument();
  expect(screen.getByText("设计专家")).toBeInTheDocument();
});
