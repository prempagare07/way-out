import { handleAuth } from "@workos-inc/authkit-nextjs";

// After AuthKit: /welcome joins the organization and sends each role to its screen.
// (A deep link that started sign-in returns there instead; requireRole sends it through /welcome if needed.)
export const GET = handleAuth({ returnPathname: "/welcome" });
