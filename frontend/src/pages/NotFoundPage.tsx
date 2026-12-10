import { Link } from "react-router-dom";
import { Button } from "@/components/ui/primitives";

export function NotFoundPage() {
  return (
    <div className="min-h-screen flex flex-col items-center justify-center p-6 text-center space-y-4">
      <h1 className="text-4xl font-bold">404</h1>
      <p className="text-sm text-muted-foreground">
        The requested TruthGuard page could not be found.
      </p>
      <Link to="/dashboard">
        <Button>Return to Dashboard</Button>
      </Link>
    </div>
  );
}
