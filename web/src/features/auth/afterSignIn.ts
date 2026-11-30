/**
 * Where somebody lands once they are signed in.
 *
 * A constant rather than a literal repeated at each call site. Four screens
 * end by sending the member into the app — signing in, changing a forced
 * password, setting a password from a link, and accepting an invitation — and
 * a path typed out by hand at each one is a string TypeScript cannot check
 * against the route table. One of them was written as "/app/dashboard", which
 * matched the pathless layout route, rendered the whole shell, and then fell
 * through to the catch-all: a member who had just created their account was
 * shown "that page does not exist" inside a working sidebar.
 */
export const AFTER_SIGN_IN = "/dashboard";
