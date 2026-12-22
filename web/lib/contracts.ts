export type Profile = {
  user_id: string; name: string; city: string; address: string | null;
  diet: "veg" | "jain" | "eggetarian" | "nonveg"; allergens: string[];
  default_budget: number | null; revision: number;
};

export type CartItem = {
  dish_id: string; dish_name: string; quantity: number; unit_price_rupees: number;
  line_total_rupees: number;
};

export type Cart = {
  items: CartItem[]; grand_total_rupees: number; estimated_delivery_minutes: number;
  restaurant: { id: string; name: string } | null; revision: number;
};

export type Review = {
  review_id: string; status: string; high_value_confirmation_required: boolean;
  preview: { items: CartItem[]; grand_total_rupees: number; estimated_delivery_minutes: number;
    delivery_address: { text: string; simulated?: boolean }; cart_revision: number };
};

export type Order = {
  order_id: string; status: string; total_rupees: number; estimated_delivery_minutes: number;
  items: CartItem[]; history: { status: string; at: string }[]; simulation: boolean;
};

export type ConversationMessage = { role: "user" | "assistant"; content: string; created_at?: string };
export type Conversation = { id: string; title: string; revision: number; pending_review: Review | null;
  last_order: { order_id: string; total_rupees: number } | null; active_turn_id?: string | null; messages?: ConversationMessage[] };

export type TurnOutcome = { code: string; text?: string; question?: string; recommendations?: {
  dish_id: string; restaurant_id: string; dish_name: string; price_rupees: number; eta_minutes: number;
}[]; review?: Review; order?: Order };

export type GenieEvent = { turn_id: string; sequence: number; tool?: string; outcome?: string;
  duration_seconds?: number; revision?: number; items?: CartItem[]; grand_total_rupees?: number;
  review_id?: string; total_rupees?: number; code?: string; text?: string; question?: string };
