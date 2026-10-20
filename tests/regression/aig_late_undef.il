autoidx 1
module \legal_true
  wire width 32 input 1 \data
  wire width 34 input 2 \index
  wire width 159 \selected
  wire \enable
  wire \all_zero
  cell $shiftx \slice_update
    parameter \A_SIGNED 0
    parameter \B_SIGNED 1
    parameter \A_WIDTH 32
    parameter \B_WIDTH 34
    parameter \Y_WIDTH 159
    connect \A \data
    connect \B \index
    connect \Y \selected
  end
  cell $eq \far_out_of_range
    parameter \A_SIGNED 0
    parameter \B_SIGNED 0
    parameter \A_WIDTH 34
    parameter \B_WIDTH 34
    parameter \Y_WIDTH 1
    connect \A \index
    connect \B 34'0000000000000000000000000000000000
    connect \Y \enable
  end
  cell $eq \legal_relation
    parameter \A_SIGNED 0
    parameter \B_SIGNED 0
    parameter \A_WIDTH 32
    parameter \B_WIDTH 32
    parameter \Y_WIDTH 1
    connect \A \selected [31:0]
    connect \B \data
    connect \Y \all_zero
  end
  cell $assert \assert_legal_select
    connect \A \all_zero
    connect \EN \enable
  end
end
autoidx 1
module \oob_claim_zero
  wire width 32 input 1 \data
  wire width 34 input 2 \index
  wire width 159 \selected
  wire \enable
  wire \all_zero
  cell $shiftx \slice_update
    parameter \A_SIGNED 0
    parameter \B_SIGNED 1
    parameter \A_WIDTH 32
    parameter \B_WIDTH 34
    parameter \Y_WIDTH 159
    connect \A \data
    connect \B \index
    connect \Y \selected
  end
  cell $eq \far_out_of_range
    parameter \A_SIGNED 0
    parameter \B_SIGNED 0
    parameter \A_WIDTH 34
    parameter \B_WIDTH 34
    parameter \Y_WIDTH 1
    connect \A \index
    connect \B 34'0000000000000000000000000100000000
    connect \Y \enable
  end
  cell $eq \claim_zero
    parameter \A_SIGNED 0
    parameter \B_SIGNED 0
    parameter \A_WIDTH 159
    parameter \B_WIDTH 159
    parameter \Y_WIDTH 1
    connect \A \selected
    connect \B 159'000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000
    connect \Y \all_zero
  end
  cell $assert \assert_zero_when_undefined
    connect \A \all_zero
    connect \EN \enable
  end
end
autoidx 1
module \oob_claim_one
  wire width 32 input 1 \data
  wire width 34 input 2 \index
  wire width 159 \selected
  wire \enable
  wire \all_zero
  cell $shiftx \slice_update
    parameter \A_SIGNED 0
    parameter \B_SIGNED 1
    parameter \A_WIDTH 32
    parameter \B_WIDTH 34
    parameter \Y_WIDTH 159
    connect \A \data
    connect \B \index
    connect \Y \selected
  end
  cell $eq \far_out_of_range
    parameter \A_SIGNED 0
    parameter \B_SIGNED 0
    parameter \A_WIDTH 34
    parameter \B_WIDTH 34
    parameter \Y_WIDTH 1
    connect \A \index
    connect \B 34'0000000000000000000000000100000000
    connect \Y \enable
  end
  cell $eq \claim_one
    parameter \A_SIGNED 0
    parameter \B_SIGNED 0
    parameter \A_WIDTH 159
    parameter \B_WIDTH 159
    parameter \Y_WIDTH 1
    connect \A \selected
    connect \B 159'111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111111
    connect \Y \all_zero
  end
  cell $assert \assert_one_when_undefined
    connect \A \all_zero
    connect \EN \enable
  end
end
