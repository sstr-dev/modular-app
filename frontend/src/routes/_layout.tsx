import {
	createFileRoute,
	Outlet,
	redirect,
	retainSearchParams,
} from "@tanstack/react-router";

import { Footer } from "@/components/Common/Footer";
import AppSidebar from "@/components/Sidebar/AppSidebar";
import {
	SidebarInset,
	SidebarProvider,
	SidebarTrigger,
} from "@/components/ui/sidebar";
import { Separator } from "@/components/ui/separator";
import { isLoggedIn } from "@/hooks/useAuth";

export const Route = createFileRoute("/_layout")({
	component: Layout,
	validateSearch: (
		search: Record<string, unknown>,
	): {
		sidebar?: boolean;
		header?: boolean;
		breadcrumb?: boolean;
		footer?: boolean;
	} => ({
		sidebar:
			search.sidebar === false || search.sidebar === "false"
				? false
				: undefined,
		breadcrumb:
			search.breadcrumb === false || search.breadcrumb === "false"
				? false
				: undefined,
		header:
			search.header === false || search.header === "false" ? false : undefined,
		footer:
			search.footer === false || search.footer === "false" ? false : undefined,
	}),
	search: {
		middlewares: [
			retainSearchParams(["sidebar", "header", "footer", "breadcrumb"]),
		],
	},
	beforeLoad: async () => {
		if (!isLoggedIn()) {
			throw redirect({
				to: "/login",
			});
		}
	},
});

function Layout() {
	const {
		sidebar = true,
		header = true,
		footer = true,
		breadcrumb = true,
	} = Route.useSearch();
	return (
		<SidebarProvider>
			{sidebar && <AppSidebar />}
			<SidebarInset>
				{header && (
					<header className="sticky top-0 z-10 flex h-16 shrink-0 items-center gap-2 border-b bg-background px-4">
						<div className="flex flex-1 items-center gap-2 px-3">
							{sidebar && (
								<SidebarTrigger className="-ml-1 text-muted-foreground" />
							)}
							<Separator
								orientation="vertical"
								className="mr-2 data-[orientation=vertical]:h-4"
							/>
							{/** Breadcrumb */}
							{breadcrumb && <span>Breadcrumb</span>}
						</div>
						<div className="ml-auto px-3">{/** NavActions */}</div>
					</header>
				)}
				<main className="flex-1 p-6 md:p-8">
					<div className="mx-auto max-w-full">
						<Outlet />
					</div>
				</main>
				{footer && <Footer />}
			</SidebarInset>
		</SidebarProvider>
	);
}
